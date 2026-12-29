import * as THREE from '/vendor/three.module.js';
import { COLORS } from './commands.js';

function roundedCuboid(width,height,depth,radius,segments=26) {
  const shape = new THREE.BoxGeometry(width,height,depth,segments,segments,segments);
  const position=shape.getAttribute('position'),normal=shape.getAttribute('normal');
  const inner = new THREE.Vector3(width/2-radius,height/2-radius,depth/2-radius);
  const lower = inner.clone().negate(), point=new THREE.Vector3(), center=new THREE.Vector3(), outward=new THREE.Vector3();
  for(let i=0;i<position.count;i++) {
    point.fromBufferAttribute(position,i);
    center.copy(point).clamp(lower,inner);
    outward.copy(point).sub(center).normalize();
    point.copy(center).addScaledVector(outward,radius);
    position.setXYZ(i,point.x,point.y,point.z);
    normal.setXYZ(i,outward.x,outward.y,outward.z);
  }
  shape.computeBoundingSphere();
  return shape;
}

function reflections(renderer) {
  const studio = new THREE.Scene();
  studio.background = new THREE.Color(0x77706b);
  for (const [x,y,z,w,h,gain] of [[-3.5,4.6,4.4,3.8,2.7,3.2],[3.8,1.2,4.0,1.25,3.4,1.5],[-.8,4.5,-3.0,3.2,1.4,2]]) {
    const panel = new THREE.Mesh(new THREE.PlaneGeometry(w,h),
      new THREE.MeshBasicMaterial({color:new THREE.Color(0xfff7ec).multiplyScalar(gain),side:THREE.DoubleSide}));
    panel.position.set(x,y,z);
    panel.lookAt(0,0,0);
    studio.add(panel);
  }
  const generator = new THREE.PMREMGenerator(renderer);
  const target = generator.fromScene(studio,.035,.1,15);
  studio.traverse(node=>{node.geometry?.dispose();node.material?.dispose();});
  generator.dispose();
  return target.texture;
}

function contactTexture() {
  const canvas = document.createElement('canvas');
  canvas.width=canvas.height=128;
  const context=canvas.getContext('2d');
  const shade=context.createRadialGradient(64,64,0,64,64,64);
  shade.addColorStop(0,'rgba(54,37,29,.32)');
  shade.addColorStop(.52,'rgba(54,37,29,.15)');
  shade.addColorStop(1,'rgba(54,37,29,0)');
  context.fillStyle=shade;
  context.fillRect(0,0,128,128);
  const texture=new THREE.CanvasTexture(canvas);
  texture.colorSpace=THREE.SRGBColorSpace;
  return texture;
}

function box(parent,material,size,radius,position) {
  const mesh=new THREE.Mesh(roundedCuboid(...size,radius),material);
  mesh.position.set(...position);
  mesh.castShadow=true;
  parent.add(mesh);
  return mesh;
}

function shapeAccessory(points,depth,bevel) {
  const contour = new THREE.Shape();
  points.forEach(([x,y],index)=>index ? contour.lineTo(x,y) : contour.moveTo(x,y));
  contour.closePath();
  return new THREE.ExtrudeGeometry(contour,{depth,bevelEnabled:true,bevelSize:bevel,bevelThickness:bevel,bevelSegments:4,steps:1});
}

export function createMascot(stage,onError) {
  const renderer=new THREE.WebGLRenderer({alpha:true,antialias:true,powerPreference:'low-power'});
  renderer.setPixelRatio(Math.min(devicePixelRatio||1,1.75));
  renderer.toneMapping=THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure=1.08;
  renderer.shadowMap.enabled=true;
  renderer.shadowMap.type=THREE.PCFSoftShadowMap;
  renderer.domElement.setAttribute('aria-hidden','true');
  stage.append(renderer.domElement);
  stage.querySelector('.portrait-fallback').hidden=true;
  const scene=new THREE.Scene();
  const camera=new THREE.PerspectiveCamera(31,1,.1,26);
  const figure=new THREE.Group(), head=new THREE.Group();
  scene.add(figure);
  figure.add(head);
  const glaze=new THREE.MeshPhysicalMaterial({
    color:COLORS.coral,roughness:.23,clearcoat:.98,clearcoatRoughness:.085,
    envMap:reflections(renderer),envMapIntensity:.66,
  });
  const cream=new THREE.MeshStandardMaterial({color:0xfac6b1,roughness:.70});
  const skin=new THREE.MeshStandardMaterial({color:0xe9a98c,roughness:.74});
  const dark=new THREE.MeshStandardMaterial({color:0x262122,roughness:.68});
  const seam=new THREE.MeshStandardMaterial({color:0xa03328,roughness:.71});
  const gold=new THREE.MeshPhysicalMaterial({color:0xf4c251,roughness:.33,clearcoat:.45});
  const violet=new THREE.MeshPhysicalMaterial({color:0x8063ae,roughness:.33,clearcoat:.68});
  const sphere=new THREE.SphereGeometry(1,24,20);
  function oval(parent,material,position,scale) {
    const mesh=new THREE.Mesh(sphere,material);
    mesh.position.set(...position);
    mesh.scale.set(...scale);
    parent.add(mesh);
    return mesh;
  }
  box(head,glaze,[2.16,2.15,1.84],.48,[0,0,0]);
  box(head,seam,[1.46,.90,.42],.19,[0,.145,.904]).scale.z=.19;
  box(head,cream,[1.41,.852,.40],.17,[0,.145,.915]).scale.z=.225;
  box(figure,dark,[1.91,.38,1.49],.16,[.025,-1.17,-.085]);
  for (const [index,x] of [-.30,.30].entries()) {
    const offset=index*.035;
    const leg=new THREE.CatmullRomCurve3([
      new THREE.Vector3(x,-.97,.49),new THREE.Vector3(x-.026,-1.07,.62),
      new THREE.Vector3(x-.052,-1.19,.72+offset),
    ]);
    figure.add(new THREE.Mesh(new THREE.TubeGeometry(leg,16,.085,14,false),skin));
    const shoe=box(figure,glaze,[.17,.245,.21],.079,[x-.056,-1.243,.75+offset]);
    shoe.rotation.set(-.115,0,-.10);
  }
  const eyes=[-.455,.455].map(x=>oval(head,dark,[x,.160,.958],[.078,.078,.026]));
  oval(head,skin,[0,-.026,.952],[.029,.037,.026]);
  const mouth=oval(head,dark,[0,-.152,.960],[.042,.053,.018]);

  const accessories={};
  for (const name of ['glasses','bow tie','star clip','headphones']) {
    const item=new THREE.Group();
    item.visible=false;
    accessories[name]=item;
    head.add(item);
  }
  for (const x of [-.455,.455]) {
    const ring=new THREE.Mesh(new THREE.TorusGeometry(.174,.022,12,44),dark);
    ring.position.set(x,.16,.997);
    accessories.glasses.add(ring);
  }
  box(accessories.glasses,dark,[.58,.025,.027],.011,[0,.176,.997]);
  const bow=shapeAccessory([[-.24,.13],[0,.045],[.24,.13],[.24,-.13],[0,-.045],[-.24,-.13]],.042,.045);
  const bowTie=new THREE.Mesh(bow,violet);
  bowTie.position.set(0,-.63,.928);
  accessories['bow tie'].add(bowTie);
  oval(accessories['bow tie'],violet,[0,-.63,1.015],[.077,.085,.06]);
  const starPoints=Array.from({length:10},(_,i)=>{
    const angle=i*Math.PI/5+Math.PI/2,length=i%2?.088:.181;
    return [Math.cos(angle)*length,Math.sin(angle)*length];
  });
  const star=new THREE.Mesh(shapeAccessory(starPoints,.035,.025),gold);
  star.position.set(.70,.63,.897);
  star.rotation.z=.17;
  accessories['star clip'].add(star);
  const arch=new THREE.CatmullRomCurve3([[-1.02,.19],[-1.045,.78],[-.76,1.09],[0,1.18],[.76,1.09],[1.045,.78],[1.02,.19]]
    .map(([x,y])=>new THREE.Vector3(x,y,.03)));
  const headphoneBand=new THREE.Mesh(new THREE.TubeGeometry(arch,48,.052,12,false),dark);
  accessories.headphones.add(headphoneBand);
  for (const x of [-1.04,1.04]) {
    box(accessories.headphones,violet,[.24,.51,.44],.105,[x,.14,.03]);
  }

  const floor=new THREE.Mesh(new THREE.PlaneGeometry(100,100),new THREE.ShadowMaterial({opacity:.082}));
  floor.rotation.x=-Math.PI/2;
  floor.position.y=-1.385;
  floor.receiveShadow=true;
  scene.add(floor);
  const contact=new THREE.Mesh(new THREE.PlaneGeometry(3.95,3.18),new THREE.MeshBasicMaterial({
    map:contactTexture(),transparent:true,depthWrite:false,toneMapped:false,
  }));
  contact.rotation.x=-Math.PI/2;
  contact.position.y=-1.381;
  contact.renderOrder=2;
  scene.add(contact);
  scene.add(new THREE.HemisphereLight(0xfff9f4,0xc4aca1,1.14));
  const key=new THREE.DirectionalLight(0xfff2e8,2.15);
  key.position.set(-3.3,6.4,4.1);
  key.castShadow=true;
  key.shadow.mapSize.set(1024,1024);
  Object.assign(key.shadow.camera,{left:-3.5,right:3.5,top:3.5,bottom:-3.5,near:.5,far:13});
  key.shadow.normalBias=.025;
  const fill=new THREE.DirectionalLight(0xffe9df,1.14);
  fill.position.set(4.9,2.7,2.9);
  const rim=new THREE.DirectionalLight(0xffddd0,1.22);
  rim.position.set(2.4,4,-4.3);
  scene.add(key,fill,rim);

  const systemReduced=matchMedia('(prefers-reduced-motion: reduce)');
  const targets={color:'coral',accessory:'none',expression:'idle',motion:true};
  let angle=-28, drag, level=0, playbackLevel=()=>0, invalid=true, frameTime=0, paused=false;
  const redShade=new THREE.Color(0x762020);
  function update(next) {
    Object.assign(targets,next);
    glaze.color.set(COLORS[targets.color] || COLORS.coral);
    seam.color.copy(glaze.color).lerp(redShade,.35);
    for(const [name,item] of Object.entries(accessories)) item.visible=targets.accessory===name;
    stage.setAttribute('aria-label','Figgy, a ceramic '+targets.color+' cuboid, '+targets.expression+
      (targets.accessory==='none'?'':', wearing '+targets.accessory));
    invalid=true;
  }
  function draw(time) {
    if (paused) return;
    requestAnimationFrame(draw);
    if (document.hidden || time-frameTime<31) return;
    const animate=targets.motion&&!systemReduced.matches;
    if (!invalid&&!animate) return;
    frameTime=time;
    invalid=false;
    const expression=targets.expression;
    const speaking=expression==='speaking', listening=expression==='listening', thinking=expression==='thinking';
    const signal=animate?(speaking?playbackLevel():listening?level:0):0;
    const float=animate?.007*Math.sin(time/580):0;
    const height=1+float+.033*signal+(listening?.014:0);
    figure.rotation.y=THREE.MathUtils.degToRad(angle);
    head.scale.set(1/Math.sqrt(height),height,1/Math.sqrt(height));
    head.rotation.z=animate?(thinking?.037:listening?-.027:0):0;
    const blink=animate&&!speaking&&time%4100>3960 ? .16 : 1;
    eyes.forEach((eye,index)=>{
      eye.position.x=(index?.455:-.455)+(thinking?.05:0);
      eye.scale.y=.078*(thinking?.69:listening?1.13:1)*blink;
    });
    mouth.visible=speaking;
    mouth.scale.y=.044+.070*signal;
    renderer.render(scene,camera);
  }
  function resize() {
    const {width,height}=stage.getBoundingClientRect();
    if (!width||!height) return;
    camera.aspect=width/height;
    camera.position.set(0,1.26,camera.aspect<1.15?6.65:6.08);
    camera.lookAt(0,-.153,0);
    camera.updateProjectionMatrix();
    renderer.setSize(width,height,false);
    invalid=true;
  }
  new ResizeObserver(resize).observe(stage);
  systemReduced.addEventListener('change',()=>{invalid=true;});
  renderer.domElement.addEventListener('pointerdown',event=>{
    if (!event.isPrimary||event.button!==0) return;
    drag={id:event.pointerId,origin:event.clientX,angle};
    renderer.domElement.setPointerCapture(event.pointerId);
  });
  renderer.domElement.addEventListener('pointermove',event=>{
    if (drag?.id!==event.pointerId) return;
    angle=drag.angle+(event.clientX-drag.origin)*.7;
    invalid=true;
  });
  renderer.domElement.addEventListener('lostpointercapture',()=>{drag=undefined;});
  renderer.domElement.addEventListener('webglcontextlost',event=>{event.preventDefault();onError('3D rendering paused.');});
  renderer.domElement.addEventListener('webglcontextrestored',()=>{invalid=true;onError('');});
  resize();
  update(targets);
  requestAnimationFrame(draw);
  return {
    update,
    setInputLevel(value){level=value;},
    setPlaybackMeter(callback){playbackLevel=callback;},
    pause(value){
      if (paused&&!value) requestAnimationFrame(draw);
      paused=value;
      invalid=true;
    },
    turn(delta){angle=delta===0?-28:angle+delta;invalid=true;},
  };
}
