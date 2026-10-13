"""VINYL: local Icecast dashboard and audio proxy."""
from flask import Flask, Response, jsonify, render_template, stream_with_context
from datetime import datetime, timezone
import requests, subprocess, time, os

app = Flask(__name__)
ICECAST = os.environ.get('VINYL_ICECAST_URL', 'http://127.0.0.1:8000').rstrip('/')
MOUNT = os.environ.get('VINYL_MOUNT', '/rapi.mp3')

def active(service):
    try:
        return subprocess.run(['systemctl','is-active',service],capture_output=True,text=True,timeout=2).stdout.strip() == 'active'
    except Exception:
        return False

def duration(seconds):
    seconds = max(0,int(seconds)); days,rem=divmod(seconds,86400); hours,rem=divmod(rem,3600); minutes=rem//60
    return f'{days}d {hours}h {minutes}m'

def start_info(s):
    try:
        dt=datetime.strptime(s,'%a, %d %b %Y %H:%M:%S %z')
        return dt.strftime('%d.%m.%Y %H:%M'), duration((datetime.now(timezone.utc)-dt).total_seconds())
    except Exception:
        return '—','—'

def memory_percent():
    try:
        with open('/proc/meminfo') as f:
            m={k:int(v.strip().split()[0]) for k,v in (line.split(':',1) for line in f)}
        return round(100*(1-m['MemAvailable']/m['MemTotal']))
    except Exception:return 0

def temperature():
    try:
        with open('/sys/class/thermal/thermal_zone0/temp') as f:return round(int(f.read())/1000,1)
    except Exception:return None

@app.get('/')
def home():return render_template("index.html")

@app.get('/api/status')
def status():
    source={}
    try:
        r=requests.get(ICECAST+'/status-json.xsl',timeout=2);r.raise_for_status()
        sources=r.json().get('icestats',{}).get('source',[])
        if isinstance(sources,dict):sources=[sources]
        source=next((x for x in sources if x.get('listenurl','').split('?')[0].endswith(MOUNT)),{})
    except Exception:pass
    since,streamup=start_info(source.get('stream_start',''))
    try:
        with open('/proc/uptime') as f:sysup=duration(float(f.read().split()[0]))
    except Exception:sysup='—'
    return jsonify(icecast=active('icecast2'),darkice=active('darkice'),stream=bool(source),listeners=source.get('listeners',0),peak=source.get('listener_peak',0),bitrate=source.get('bitrate',0),station=source.get('server_name','RaspberryPi Stream'),since=since,streamup=streamup,sysup=sysup,temp=temperature(),ram=memory_percent())

@app.get('/audio')
def audio_proxy():
    try:
        upstream=requests.get(ICECAST+MOUNT,stream=True,timeout=(3,15))
        upstream.raise_for_status()
    except requests.RequestException:
        return Response('Icecast nicht erreichbar',status=502)
    def chunks():
        try:
            for chunk in upstream.iter_content(chunk_size=16384):
                if chunk:yield chunk
        finally:upstream.close()
    return Response(stream_with_context(chunks()),content_type='audio/mpeg',headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})

if __name__=='__main__':
    app.run(host=os.environ.get('VINYL_HOST', '0.0.0.0'),port=int(os.environ.get('VINYL_PORT', '8080')),threaded=True)
