// Figgy's handheld body in 3D, for the window, the desktop pet and the welcome page. The model is made from the real print files (scripts/build_pet_model.py),
// so sizes here are millimetres: x to the right, y up from the desk, z toward the viewer.
import * as THREE from '/vendor/three.module.js';
import { FACE_HEIGHT, FACE_WIDTH, HATS, createFacePainter, createFacePicker } from './faces.js';

export { HATS };
const PROP=new THREE.Vector3(0,69.4,14.5); // Where the sprout and the hats plug into the button.
const TURN=-.3; // He stands a little sideways, so that he looks solid and not flat.
const RATE={sleepy:10,unimpressed:15}; // Frames a second. He is on screen all day, so he rests cheaply.

function studio(renderer) {
  const room=new THREE.Scene();
  room.background=new THREE.Color(0x23252c);
  for(const [x,y,z,width,height,color,gain] of [
    [-5,6,5,5,4,0xffffff,9],[6,3,4,1.4,6,0xdfe8ff,7],[0,8,-3,7,2.4,0xffffff,6],[-7,1,-3,1.6,6,0xcfe0ff,6],[0,-5,4,8,2,0xffffff,.7],
  ]) {
    const panel=new THREE.Mesh(new THREE.PlaneGeometry(width,height),
      new THREE.MeshBasicMaterial({color:new THREE.Color(color).multiplyScalar(gain),side:THREE.DoubleSide}));
    panel.position.set(x,y,z);
    panel.lookAt(0,0,0);
    room.add(panel);
  }
  const generator=new THREE.PMREMGenerator(renderer);
  const {texture}=generator.fromScene(room,.03,.1,30);
  room.traverse(node=>{node.geometry?.dispose();node.material?.dispose();});
  generator.dispose();
  return texture;
}

function materials(renderer) {
  const envMap=studio(renderer);
  const make=options=>new THREE.MeshPhysicalMaterial({envMap,envMapIntensity:.8,clearcoatRoughness:.22,...options});
  return {
    shell:make({color:0x3a3e49,roughness:.4,clearcoat:.55}),
    black:make({color:0x15171c,roughness:.36,clearcoat:.7}),
    lime:make({color:0xb4e01f,roughness:.32,clearcoat:.75,envMapIntensity:.55}),
    plate:make({color:0x08080b,roughness:.1,clearcoat:1,clearcoatRoughness:.04}),
  };
}

function readModel(buffer,looks) {
  const size=new DataView(buffer).getUint32(0,true), start=4+size;
  const {step,parts}=JSON.parse(new TextDecoder().decode(new Uint8Array(buffer,4,size)));
  const groups={};
  const standsOut=new Set(['06-hang-loop','08-headphones','13-talk-button','19-sprout','11-top-hat','14-beanie']);
  for(const {name,group,material,position,normal,index} of parts) {
    const shape=new THREE.BufferGeometry();
    // Unpacked here, because the graphics driver would otherwise convert the small numbers again for every frame.
    shape.setAttribute('position',new THREE.BufferAttribute(
      Float32Array.from(new Int16Array(buffer,start+position[0],position[1]),value=>value*step),3));
    shape.setAttribute('normal',new THREE.BufferAttribute(
      Float32Array.from(new Int8Array(buffer,start+normal[0],normal[1]),value=>value/127),3));
    shape.setIndex(new THREE.BufferAttribute(new Uint32Array(buffer,start+index[0],index[1]),1));
    const mesh=new THREE.Mesh(shape,looks[material]);
    mesh.castShadow=standsOut.has(name); // The body needs no shadow of its own: only what stands out from it does.
    mesh.receiveShadow=true;
    (groups[group]??=new THREE.Group()).add(mesh);
  }
  return groups;
}

function softShadow() {
  const canvas=document.createElement('canvas');
  canvas.width=canvas.height=128;
  const pen=canvas.getContext('2d'), shade=pen.createRadialGradient(64,64,6,64,64,64);
  shade.addColorStop(0,'rgba(0,0,0,.5)');
  shade.addColorStop(.55,'rgba(0,0,0,.2)');
  shade.addColorStop(1,'rgba(0,0,0,0)');
  pen.fillStyle=shade;
  pen.fillRect(0,0,128,128);
  const shadow=new THREE.Mesh(new THREE.PlaneGeometry(108,104),
    new THREE.MeshBasicMaterial({map:new THREE.CanvasTexture(canvas),transparent:true,depthWrite:false,toneMapped:false}));
  shadow.rotation.x=-Math.PI/2;
  shadow.position.y=.1;
  return shadow;
}

// A value that swings to its target like something with weight.
function spring(value=0,stiffness=120,damping=14) {
  let speed=0;
  return {
    get value() {return value;},
    push(amount) {speed+=amount;},
    step(target,time) {
      speed+=((target-value)*stiffness-speed*damping)*time;
      return value+=speed*time;
    },
  };
}

export async function createCube(stage,{model='/figgy-cube.bin'}={}) {
  let buffer=model; // The welcome page carries the model inside itself and passes its bytes.
  if(typeof model==='string') {
    const response=await fetch(model);
    if(!response.ok) throw new Error('Figgy’s 3D model could not be loaded.');
    buffer=await response.arrayBuffer();
  }
  const renderer=new THREE.WebGLRenderer({alpha:true,antialias:true,powerPreference:'low-power'});
  renderer.toneMapping=THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure=1.12;
  renderer.shadowMap.enabled=true;
  renderer.shadowMap.type=THREE.PCFSoftShadowMap;
  renderer.shadowMap.autoUpdate=false; // Redrawn below, less often while he rests.
  renderer.domElement.setAttribute('aria-hidden','true');
  stage.append(renderer.domElement);

  const scene=new THREE.Scene(), camera=new THREE.PerspectiveCamera(20,1,50,900);
  const groups=readModel(buffer,materials(renderer));
  // The feet stay on the ground while everything above them moves.
  const figure=new THREE.Group(), upper=new THREE.Group(), top=new THREE.Group();
  const feet=groups.feet, shadow=softShadow();
  scene.add(figure,shadow);
  figure.add(feet,upper);
  upper.position.y=4;
  for(const name of ['body','headphones']) {
    groups[name].position.y=-4;
    upper.add(groups[name]);
  }
  // Only the outside of the body is in the model, so a dark block keeps light from showing through its openings.
  const core=new THREE.Mesh(new THREE.BoxGeometry(57,54,62),new THREE.MeshBasicMaterial({color:0x050506}));
  core.position.set(0,34.5,-1.5);
  groups.body.add(core);
  top.position.copy(PROP).y-=4;
  upper.add(top);
  for(const name of ['button',...HATS]) {
    groups[name].position.copy(PROP).negate();
    top.add(groups[name]);
  }
  const screen=document.createElement('canvas'), paint=createFacePainter(screen,2.4);
  const picture=new THREE.CanvasTexture(screen);
  picture.colorSpace=THREE.SRGBColorSpace;
  const face=new THREE.Mesh(new THREE.PlaneGeometry(42,42*FACE_HEIGHT/FACE_WIDTH),
    new THREE.MeshBasicMaterial({map:picture,transparent:true,blending:THREE.AdditiveBlending,depthWrite:false,toneMapped:false}));
  face.position.set(0,32.5,35.25);
  groups.body.add(face);

  scene.add(new THREE.HemisphereLight(0xffffff,0x5a6070,.9));
  const key=new THREE.DirectionalLight(0xfff4e6,2.6);
  key.position.set(-90,190,150);
  key.castShadow=true;
  key.shadow.mapSize.set(512,512);
  Object.assign(key.shadow.camera,{left:-75,right:75,top:75,bottom:-75,near:60,far:420});
  key.shadow.normalBias=.6;
  key.shadow.radius=5;
  key.target.position.set(0,35,0);
  const rim=new THREE.DirectionalLight(0xbfd4ff,2.2);
  rim.position.set(120,90,-130);
  const edge=new THREE.DirectionalLight(0xffffff,1.3);
  edge.position.set(-140,40,-60);
  scene.add(key,key.target,rim,edge);

  const picker=createFacePicker();
  const still=matchMedia('(prefers-reduced-motion: reduce)');
  const state={phase:'offline',muted:false,cutShort:false,working:false,motion:true,held:false};
  const look={x:0,y:0,near:false}, eyes={x:0,y:0,near:false};
  const lean=spring(0,90,11), nod=spring(0,90,11), turn=spring(TURN,60,11), squash=spring(1,260,13), hop=spring(0,190,15),
    wag=spring(0,150,6), press=spring(0,420,22), swing={x:0,y:0};
  let frames=0, level=0, heard=0, hat='sprout', previous=0, lastFace, dead=false, paused=false, rest;

  // Something happened, so do not wait out a slow idle frame.
  function hurry() {
    if(dead||paused) return;
    clearTimeout(rest);
    rest=setTimeout(()=>requestAnimationFrame(draw),0);
  }

  function wear(name) {
    hat=HATS.includes(name)?name:'sprout';
    for(const each of HATS) groups[each].visible=each===hat;
    renderer.shadowMap.needsUpdate=true;
  }

  function react(name) {
    if(name==='listening') {hop.push(55);wag.push(5);}
    else if(name==='roasting') {squash.push(-2.2);wag.push(6);}
    else if(name==='burn') {hop.push(120);wag.push(9);}
    else if(name==='zipped') squash.push(-2.4);
    else if(name==='carried') squash.push(1.8);
    else if(lastFace==='carried') {squash.push(-3.6);wag.push(8);}
    else if(lastFace==='sleepy') squash.push(2);
  }

  function pose(name,t,time) {
    const goal={lean:0,nod:0,turn:TURN,squash:1,hop:0,wag:0};
    const loud=heard;
    switch(name) {
      case 'unimpressed':
        goal.squash=1+.012*Math.sin(t*1.9);
        goal.turn=TURN+.07*Math.sin(t*.45)+(look.near?look.x*.3:0);
        goal.nod=look.near?look.y*.1:0;
        goal.wag=.06*Math.sin(t*1.7);
        break;
      case 'listening': // Leans in with one ear, and grows with your voice.
        goal.lean=-.13+.02*Math.sin(t*2);
        goal.nod=.1;
        goal.turn=TURN+.12;
        goal.squash=1.02+.05*loud;
        goal.wag=.3*loud*Math.sin(t*9);
        break;
      case 'thinking': // Rocks and looks up. During a job he works faster.
        goal.lean=.09*Math.sin(t*(state.working?3.4:1.7));
        goal.nod=-.1+.03*Math.sin(t*2.3);
        goal.turn=TURN+.26*Math.sin(t*.8);
        goal.wag=.34*Math.sin(t*(state.working?8:4.2));
        goal.hop=state.working?1.6*Math.abs(Math.sin(t*3.4)):0;
        break;
      case 'roasting': // Every loud word pushes him up.
        goal.squash=1+.11*loud-.015;
        goal.hop=5*loud;
        goal.lean=.07*Math.sin(t*3.1)*(.4+loud);
        goal.nod=.05+.09*loud;
        goal.turn=TURN+.16*Math.sin(t*1.3);
        goal.wag=.4*loud*Math.sin(t*13);
        break;
      case 'burn':
        goal.nod=t>.7?.08*Math.sin(t*5)*Math.exp(-(t-.7)):0;
        goal.lean=.06;
        break;
      case 'sleepy':
        goal.squash=.965+.02*Math.sin(t*1.4);
        goal.nod=.13+.02*Math.sin(t*1.4);
        goal.lean=.05;
        goal.wag=.03*Math.sin(t*1.4);
        break;
      case 'zipped': goal.lean=.03*Math.sin(t*2);break;
      case 'carried': // Hangs behind the hand that carries him.
        goal.lean=THREE.MathUtils.clamp(-swing.x*.0011,-.55,.55);
        goal.nod=THREE.MathUtils.clamp(swing.y*.0007,-.3,.3);
        goal.squash=1.05;
        goal.hop=4;
        goal.wag=THREE.MathUtils.clamp(-swing.x*.0016,-.8,.8);
        break;
      default: goal.turn=TURN+.14*Math.sin(t*1.1);goal.nod=.06;
    }
    figure.rotation.set(0,turn.step(goal.turn,time),0);
    upper.rotation.set(nod.step(goal.nod,time),0,lean.step(goal.lean,time));
    const tall=THREE.MathUtils.clamp(squash.step(goal.squash,time),.8,1.2), wide=1/Math.sqrt(tall);
    upper.scale.set(wide,tall,wide);
    const up=Math.max(0,hop.step(goal.hop,time));
    figure.position.y=up;
    shadow.material.opacity=1/(1+up*.07);
    shadow.scale.setScalar(wide*(1+up*.012));
    top.rotation.set(0,0,wag.step(goal.wag,time)*(hat==='sprout'?1:.3)); // A hat that swings as far would cut into his head.
    top.position.y=PROP.y-4-Math.max(0,press.step(0,time));
    const beat=1+(name==='roasting'||name==='listening'?.022*loud:0);
    groups.headphones.scale.set(beat,1,1);
  }

  function draw(milliseconds) {
    if(dead||paused) return;
    const now=milliseconds/1000;
    const name=picker.update(state,now);
    const moving=state.motion&&!still.matches;
    const settling=now-picker.since<2||state.held||look.near;
    const rate=!moving?8:settling?40:RATE[name]??36;
    // Asking for every screen refresh and skipping most of them costs almost as much as drawing them.
    rest=setTimeout(()=>requestAnimationFrame(draw),Math.max(0,1000/rate-8));
    // Springs need short steps, so a late frame is played in several.
    const passed=Math.min(.1,now-previous);
    previous=now;
    heard+=(level-heard)*Math.min(1,passed*(level>heard?26:12));
    swing.x*=Math.exp(-passed*7);
    swing.y*=Math.exp(-passed*7);
    const target=state.held?{x:THREE.MathUtils.clamp(-swing.x/900,-1,1),y:THREE.MathUtils.clamp(-swing.y/900,-1,1)}:look;
    eyes.x+=(target.x-eyes.x)*Math.min(1,passed*12);
    eyes.y+=(target.y-eyes.y)*Math.min(1,passed*12);
    eyes.near=look.near;
    if(name!==lastFace) {
      if(moving) react(name);
      lastFace=name;
    }
    const t=now-picker.since;
    if(moving) for(let left=passed;left>1e-4;left-=1/120) pose(name,t,Math.min(left,1/120));
    else figure.rotation.y=TURN;
    paint(name,moving?t:2,{level:heard,look:eyes});
    picture.needsUpdate=true;
    if(settling||!RATE[name]||++frames%5===1) renderer.shadowMap.needsUpdate=true;
    renderer.render(scene,camera);
  }

  function resize() {
    const {width,height}=stage.getBoundingClientRect();
    if(!width||!height) return;
    camera.aspect=width/height;
    camera.position.set(0,92,372);
    camera.lookAt(0,45.5,0);
    camera.updateProjectionMatrix();
    renderer.setPixelRatio(Math.min(devicePixelRatio||1,2));
    renderer.setSize(width,height,false);
    if(previous) renderer.render(scene,camera); // A new size empties the picture, and the next frame can be a while.
  }

  const watcher=new ResizeObserver(resize);
  watcher.observe(stage);
  renderer.domElement.addEventListener('webglcontextlost',event=>event.preventDefault());
  resize();
  wear(hat);
  requestAnimationFrame(draw);
  return {
    get face() {return picker.face;},
    wear,
    update(next) {
      const {phase,held}=state;
      Object.assign(state,next);
      if(state.phase!==phase||state.held!==held) hurry();
    },
    setLevel(value) {level=THREE.MathUtils.clamp(value,0,1);},
    lookAt(x,y,near) {Object.assign(look,near?{x,y,near}:{x:0,y:0,near});if(near) picker.wake(performance.now()/1000);},
    carry(x,y) {swing.x+=x*9;swing.y+=y*9;},
    pat() {press.push(150);squash.push(-1.5);wag.push(7);picker.wake(performance.now()/1000);hurry();},
    pause(on) {paused=on;if(on) clearTimeout(rest);else hurry();},
    destroy() {dead=true;clearTimeout(rest);watcher.disconnect();renderer.dispose();},
  };
}
