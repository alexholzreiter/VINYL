
import * as THREE from 'https://esm.sh/three@0.168.0';
const host=document.getElementById('three-stage');
try {
const scene=new THREE.Scene();scene.background=null;
const camera=new THREE.PerspectiveCamera(35,1,.1,100);camera.position.set(5.8,9.8,11.8);camera.lookAt(0,.1,0);
const renderer=new THREE.WebGLRenderer({antialias:true,alpha:true,powerPreference:'default'});renderer.setPixelRatio(Math.min(window.devicePixelRatio||1,2));renderer.shadowMap.enabled=true;renderer.shadowMap.type=THREE.PCFSoftShadowMap;renderer.outputColorSpace=THREE.SRGBColorSpace;renderer.toneMapping=THREE.ACESFilmicToneMapping;renderer.toneMappingExposure=1.45;host.appendChild(renderer.domElement);
const metal=new THREE.MeshStandardMaterial({color:0xa4aab0,metalness:.9,roughness:.26});
const black=new THREE.MeshStandardMaterial({color:0x111216,metalness:.24,roughness:.35});
const rubber=new THREE.MeshStandardMaterial({color:0x0a0a0c,roughness:.9});
const champagne=new THREE.MeshStandardMaterial({color:0xd3ad75,metalness:.75,roughness:.3});
const deckmat=new THREE.MeshStandardMaterial({color:0x292b32,metalness:.28,roughness:.44});
const add=(geo,mat,x=0,y=0,z=0,parent=scene)=>{const o=new THREE.Mesh(geo,mat);o.position.set(x,y,z);o.castShadow=true;o.receiveShadow=true;parent.add(o);return o};
const box=(w,h,d,mat,x,y,z,parent)=>add(new THREE.BoxGeometry(w,h,d),mat,x,y,z,parent);
const cyl=(r1,r2,h,mat,x,y,z,parent)=>add(new THREE.CylinderGeometry(r1,r2,h,96),mat,x,y,z,parent);
const rounded=(w,h,d,r,mat,x,y,z)=>{const shape=new THREE.Shape();shape.moveTo(-w/2+r,-d/2);shape.lineTo(w/2-r,-d/2);shape.quadraticCurveTo(w/2,-d/2,w/2,-d/2+r);shape.lineTo(w/2,d/2-r);shape.quadraticCurveTo(w/2,d/2,w/2-r,d/2);shape.lineTo(-w/2+r,d/2);shape.quadraticCurveTo(-w/2,d/2,-w/2,d/2-r);shape.lineTo(-w/2,-d/2+r);shape.quadraticCurveTo(-w/2,-d/2,-w/2+r,-d/2);const g=new THREE.ExtrudeGeometry(shape,{depth:h,bevelEnabled:true,bevelSegments:3,steps:1,bevelSize:.07,bevelThickness:.06,curveSegments:8});g.rotateX(-Math.PI/2);return add(g,mat,x,y,z)};
// The geometry is entirely original; the supplied repository is used as a visual reference only.
rounded(9.8,.55,7.8,.42,deckmat,0,-.23,0);
box(9.25,.035,7.22,new THREE.MeshStandardMaterial({color:0x45474c,metalness:.7,roughness:.28}),0,.13,0);
for(const x of [-4.05,4.05])for(const z of [-3.12,3.12])cyl(.21,.24,.18,rubber,x,-.62,z);
// Platter centered on the left, leaving space for a parked arm at right.
const platter=new THREE.Group();platter.position.set(-1.25,.19,0);scene.add(platter);
cyl(2.96,2.96,.17,metal,0,0,0,platter);
cyl(2.89,2.89,.03,rubber,0,.105,0,platter);
const record=new THREE.Group();record.position.y=.20;platter.add(record);
cyl(2.76,2.76,.055,new THREE.MeshStandardMaterial({color:0x08090c,metalness:.4,roughness:.24}),0,0,0,record);
// High-contrast, procedural vinyl surface: no external image assets required.
const vinylCanvas=document.createElement('canvas');vinylCanvas.width=vinylCanvas.height=1024;
const vctx=vinylCanvas.getContext('2d');const mid=512;
vctx.fillStyle='#090a0d';vctx.fillRect(0,0,1024,1024);
for(let r=145;r<495;r+=2.15){const shade=Math.round(30+14*Math.sin(r*.42)+10*Math.sin(r*.083));vctx.strokeStyle=`rgba(${shade+8},${shade+10},${shade+16},${.38+.17*Math.sin(r*.24)})`;vctx.lineWidth=(r%9<3)?1.7:.75;vctx.beginPath();vctx.arc(mid,mid,r,0,Math.PI*2);vctx.stroke()}
const vinylTexture=new THREE.CanvasTexture(vinylCanvas);vinylTexture.colorSpace=THREE.SRGBColorSpace;
const vinylTop=new THREE.Mesh(new THREE.CircleGeometry(2.755,192),new THREE.MeshStandardMaterial({map:vinylTexture,metalness:.48,roughness:.24,side:THREE.DoubleSide}));vinylTop.rotation.x=-Math.PI/2;vinylTop.position.y=.031;record.add(vinylTop);
// Reflective highlights on the grooved playing surface.
for(const [radius,opacity] of [[2.58,.12],[2.26,.10],[1.91,.08],[1.5,.1]]){const line=new THREE.Mesh(new THREE.RingGeometry(radius,radius+.012,192),new THREE.MeshBasicMaterial({color:0xd5d7dc,transparent:true,opacity,side:THREE.DoubleSide,depthWrite:false}));line.rotation.x=-Math.PI/2;line.position.y=.037;record.add(line)}
const grooves=new THREE.MeshStandardMaterial({color:0x555760,metalness:.45,roughness:.3,side:THREE.DoubleSide});
for(let i=0;i<42;i++){const r=.91+i*.042;const ring=new THREE.Mesh(new THREE.RingGeometry(r,r+.006,128),grooves);ring.rotation.x=-Math.PI/2;ring.position.y=.039;record.add(ring)}
const labelmat=new THREE.MeshStandardMaterial({color:0xc9a06c,metalness:.17,roughness:.6});cyl(.84,.84,.039,labelmat,0,.058,0,record);
const labelring=new THREE.MeshStandardMaterial({color:0x543d2b,roughness:.8});for(const r of [.62,.71]){const ring=new THREE.Mesh(new THREE.RingGeometry(r,r+.009,100),labelring);ring.rotation.x=-Math.PI/2;ring.position.y=.082;record.add(ring)}
cyl(.075,.075,.1,metal,0,.16,0,record);
// Decals on the disc label (rotate with the record).
const c=document.createElement('canvas');c.width=c.height=512;const cx=c.getContext('2d');cx.fillStyle='#35271e';cx.textAlign='center';cx.font='bold 66px Arial';cx.fillText('VINYL',256,237);cx.font='24px Arial';cx.fillText('RASPBERRY PI RADIO',256,287);const tx=new THREE.CanvasTexture(c);tx.colorSpace=THREE.SRGBColorSpace;const decal=new THREE.Mesh(new THREE.PlaneGeometry(1.48,1.48),new THREE.MeshBasicMaterial({map:tx,transparent:true,depthWrite:false}));decal.rotation.x=-Math.PI/2;decal.position.y=.087;record.add(decal);
// Tonearm pivots at the right rear; rests to the right of the platter.
const pivotX=3.35,pivotZ=-2.35;
cyl(.52,.52,.13,black,pivotX,.23,pivotZ);cyl(.41,.41,.19,metal,pivotX,.35,pivotZ);cyl(.22,.22,.12,black,pivotX,.49,pivotZ);
const arm=new THREE.Group();arm.position.set(pivotX,.52,pivotZ);scene.add(arm);
const armMat=new THREE.MeshStandardMaterial({color:0xc6cbd0,metalness:.94,roughness:.2});
const segment=(a,b,r,mat,parent=arm)=>{const p=new THREE.Vector3(...a),q=new THREE.Vector3(...b),delta=q.clone().sub(p);const mesh=add(new THREE.CylinderGeometry(r,r,delta.length(),16),mat,0,0,0,parent);mesh.position.copy(p.add(q).multiplyScalar(.5));mesh.quaternion.setFromUnitVectors(new THREE.Vector3(0,1,0),delta.normalize());return mesh};
// Arm points toward front in parked position; play rotates inward to record outer edge.
segment([0,0,0],[0,.015,3.05],.078,armMat);segment([0,.015,3.05],[-.35,-.06,3.49],.074,armMat);
// Chrome counterweight behind the bearing.
segment([0,.015,0],[0,.015,-.76],.10,armMat);
const weight=cyl(.25,.25,.36,metal,0,.02,-.68,arm);weight.rotation.x=Math.PI/2;
// Offset headshell and visible stylus.
segment([-.35,-.06,3.49],[-.48,-.13,3.62],.035,armMat);
box(.48,.13,.49,black,-.46,-.16,3.64,arm);box(.34,.045,.31,champagne,-.46,-.235,3.72,arm);
const stylus=segment([-.46,-.24,3.72],[-.46,-.36,3.75],.012,champagne);
cyl(.27,.27,.14,metal,0,.05,0,arm);box(.24,.2,.6,black,0,.06,-.48,arm);
// Rest support (does not rotate with the arm).
box(.32,.32,.34,black,3.35,.32,1.15);box(.38,.08,.42,metal,3.35,.51,1.15);
// Hardware: power button, speed control and small gold status indicator.
cyl(.26,.26,.09,black,3.62,.2,2.75);cyl(.19,.19,.1,metal,3.62,.26,2.75);
cyl(.11,.11,.035,champagne,4.12,.18,2.65);
for(let i=0;i<8;i++){box(.08,.02,.08,metal,-4.2+i*.16,.17,3.05)}
scene.add(new THREE.HemisphereLight(0xe2e7ff,0x352619,3.3));
const key=new THREE.DirectionalLight(0xffe2b6,4.5);key.position.set(-3,10,8);key.castShadow=true;key.shadow.mapSize.set(1024,1024);key.shadow.camera.left=-10;key.shadow.camera.right=10;key.shadow.camera.top=10;key.shadow.camera.bottom=-10;scene.add(key);
const fill=new THREE.PointLight(0xb0caff,90);fill.position.set(5,6,-3);scene.add(fill);
let playing=false,angle=0,last=performance.now();
// Parked arm is outside the disc; the inward swing lands at the outer groove.
const PARK=0,PLAY=-.63;
window.vinylSetPlaying=v=>{playing=!!v};
window.vinylSetPlaying(!document.getElementById('audio').paused);
function resize(){const w=host.clientWidth,h=host.clientHeight;if(w&&h){camera.aspect=w/h;camera.updateProjectionMatrix();renderer.setSize(w,h,false)}}new ResizeObserver(resize).observe(host);resize();
let drag=false,lastX=0;host.addEventListener('pointerdown',e=>{drag=true;lastX=e.clientX;host.setPointerCapture(e.pointerId)});host.addEventListener('pointerup',()=>drag=false);host.addEventListener('pointercancel',()=>drag=false);let yaw=0;host.addEventListener('pointermove',e=>{if(!drag)return;yaw=Math.max(-.4,Math.min(.4,yaw+(e.clientX-lastX)*.003));lastX=e.clientX});
function frame(now){requestAnimationFrame(frame);const dt=Math.min(.05,(now-last)/1000);last=now;if(playing)record.rotation.y-=Math.PI*2*(33.333/60)*dt;const goal=playing?PLAY:PARK;angle+=(goal-angle)*Math.min(1,dt*2.2);arm.rotation.y=angle;camera.position.x=5.8+Math.sin(yaw)*4;camera.position.z=11.8+Math.cos(yaw)*.3;camera.lookAt(0,.1,0);renderer.render(scene,camera)}requestAnimationFrame(frame);
document.getElementById('three-loading')?.remove();
}catch(err){document.getElementById('three-loading').textContent='3D konnte nicht geladen werden: '+err.message;console.error(err)}
