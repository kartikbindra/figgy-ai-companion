// Figgy's faces, drawn for the screen of his 3D body, and what he can wear. They are the handheld's eight faces (firmware/arduino/figgy_handheld/faces.h),
// on the same 160 x 128 grid but with smooth edges, plus one for being carried.
export const FACE_WIDTH=160, FACE_HEIGHT=128;
export const HATS=['sprout','top hat','beanie'];
const WHITE='#f4f6fb', LIME='#c8f031', AMBER='#ffb52e', ORANGE='#ff8a2a', RED='#ff4a3d', GRAY='#8d929c', SCREEN='#07070a';
const SLEEPY_AFTER=120, BURN=4.5, ZIPPED=3;

const clamp=(value,low=0,high=1)=>Math.min(high,Math.max(low,value));
const ease=x=>{x=clamp(x);return x*x*(3-2*x);};
const blinks=(t,every)=>t%every<.13;

// Chooses the face from what Figgy is doing, and adds a short reaction when a spoken reply ends.
export function createFacePicker() {
  let last='offline', reaction, reactUntil=0, idleSince=0, spokeAt=-Infinity;
  const picker={
    face:'lost', since:0,
    wake(now) {idleSince=now;},
    update({phase,muted=false,cutShort=false,held=false},now) {
      if(phase==='speaking') spokeAt=now;
      if(phase==='idle'&&last!=='idle') {
        idleSince=now;
        reaction=cutShort||muted?'zipped':'burn';
        reactUntil=now-spokeAt<2?now+(reaction==='zipped'?ZIPPED:BURN):0;
        spokeAt=-Infinity;
      }
      last=phase;
      const next=held?'carried':phase==='listening'?'listening':phase==='thinking'?'thinking':phase==='speaking'?'roasting':
        phase!=='idle'?'lost':now<reactUntil?reaction:now-idleSince>=SLEEPY_AFTER?'sleepy':'unimpressed';
      if(next!==picker.face) {picker.face=next;picker.since=now;}
      return picker.face;
    },
  };
  return picker;
}

export function createFacePainter(canvas,scale=4) {
  canvas.width=FACE_WIDTH*scale;
  canvas.height=FACE_HEIGHT*scale;
  // Kept in ordinary memory: fetching each picture back from the graphics chip costs far more than drawing it.
  const pen=canvas.getContext('2d',{willReadFrequently:true});
  pen.scale(scale,scale);
  pen.lineCap=pen.lineJoin='round';

  // An oval with lids. The top lid covers `top` of its height and can slope, and the bottom lid covers `bottom`.
  function eye(x,y,rx,ry,{top=0,slope=0,bottom=0,color=WHITE}={}) {
    pen.save();
    pen.beginPath();
    pen.moveTo(x-rx-2,y-ry+top-slope*(rx+2));
    pen.lineTo(x+rx+2,y-ry+top+slope*(rx+2));
    pen.lineTo(x+rx+2,y+ry-bottom);
    pen.lineTo(x-rx-2,y+ry-bottom);
    pen.closePath();
    pen.clip();
    pen.beginPath();
    pen.ellipse(x,y,rx,ry,0,0,Math.PI*2);
    pen.fillStyle=color;
    pen.fill();
    pen.restore();
  }
  function stroke(points,width,color=WHITE) {
    pen.beginPath();
    points.forEach(([x,y],index)=>index?pen.lineTo(x,y):pen.moveTo(x,y));
    pen.lineWidth=width;
    pen.strokeStyle=color;
    pen.stroke();
  }
  // A mouth. A positive bend smiles, and the skew lifts its right end.
  function mouth(x,y,half,bend,skew,width,color=WHITE) {
    pen.beginPath();
    pen.moveTo(x-half,y+skew);
    pen.quadraticCurveTo(x,y+bend*2,x+half,y-skew);
    pen.lineWidth=width;
    pen.strokeStyle=color;
    pen.stroke();
  }
  const closed=(x,y,half,color=WHITE)=>stroke([[x-half,y],[x+half,y]],5,color);
  const box=(x,y,width,height,color=WHITE)=>{pen.fillStyle=color;pen.fillRect(x,y,width,height);};

  const faces={
    unimpressed(t,{look}) {
      const g=t%7; // Now and then it looks away and back.
      const glance=look.near?look.x*9:6-14*(ease((g-3)*4)-ease((g-4.6)*4));
      const down=look.near?look.y*7:0;
      for(const side of [-1,1]) {
        const x=80+side*44+glance;
        if(blinks(t,4.3)) closed(x,58+down,24);
        else eye(x,50+down,27,27,{top:look.near?16:24,slope:side*-.09});
      }
      mouth(84+glance*.4,99+down*.5,17,4,4,4.5);
    },
    listening(t,{level}) {
      pen.strokeStyle=LIME;
      pen.lineWidth=2.5+Math.sin(t*4)*.8+level*3;
      pen.beginPath();
      pen.roundRect(3,3,154,122,17);
      pen.stroke();
      const bob=Math.sin(t*2)*1.5;
      for(const side of [-1,1]) {
        if(blinks(t,3.6)) closed(80+side*40,50,21,LIME);
        else eye(80+side*40,48+bob,24,29+level*3,{top:4,color:LIME});
      }
      for(let i=0;i<9;i++) { // Your voice, tallest in the middle.
        const shape=Math.abs(Math.sin(t*(5+i*.7)+i*1.9))*(1-Math.abs(i-4)/6);
        const bar=1.5+13*shape*level;
        stroke([[51+i*7,104-bar],[51+i*7,104+bar]],4,LIME);
      }
    },
    thinking(t) {
      const swing=Math.sin(t*.9), glance=(swing>0?9:-9)*ease(Math.abs(swing)*3);
      eye(36+glance,46,24,24,{top:22,slope:-.05,bottom:5});
      eye(124+glance,44,24,25,{top:6,slope:.05});
      stroke([[102+glance,12],[146+glance,7+Math.sin(t*2)*2]],4.5);
      for(let i=0;i<3;i++) {
        const lift=Math.max(0,Math.sin(t*5-i*.9));
        eye(62+i*18,104-lift*6,3+lift*2,3+lift*2,{color:lift>.4?LIME:GRAY});
      }
    },
    roasting(t,{level}) {
      const hot=level>.62, color=hot?ORANGE:WHITE, shake=hot?Math.sin(t*60)*1.2:0;
      eye(36+shake,48,27,25,{top:24,slope:.28,bottom:2,color});
      eye(124+shake,48,27,25,{top:20,slope:-.28,bottom:2,color});
      stroke([[14+shake,17],[57+shake,31]],5.5,color);
      stroke([[104+shake,28],[147+shake,11-level*4]],5.5,color);
      const high=3+level*17, wide=20+level*7;
      eye(82,99,wide,high,{top:high>5?high*.55:0,slope:-.08,color});
      if(high>9) eye(82,99+high*.55,wide*.5,high*.36,{color:RED});
    },
    burn(t) {
      const y=-46+72*ease(t*1.5); // The sunglasses drop in.
      if(y<20) for(const side of [-1,1]) eye(80+side*44,50,27,27,{top:24,slope:side*-.09});
      pen.fillStyle=WHITE;
      pen.beginPath();
      pen.roundRect(8,y,144,9,3);
      for(const x of [14,86]) pen.roundRect(x,y+4,60,31,[2,2,17,17]);
      pen.fill();
      for(const x of [14,86]) stroke([[x+12,y+13],[x+25,y+26]],5,SCREEN);
      const shine=1-Math.abs((t-1.25)/.4);
      if(shine>0) for(const [x,top] of [[18,14],[146,20],[148,82]]) {
        stroke([[x-7*shine,top],[x+7*shine,top]],2.5);
        stroke([[x,top-7*shine],[x,top+7*shine]],2.5);
      }
      mouth(86,99,24,5,7,5);
    },
    sleepy(t) {
      const breath=Math.sin(t*1.4), open=(breath+1)/2, bob=breath*3;
      for(const side of [-1,1]) mouth(80+side*42,57+bob,22,7,0,5,GRAY);
      pen.beginPath();
      pen.ellipse(80,96+bob,4+open*3,2.5+open*5,0,0,Math.PI*2);
      pen.strokeStyle=GRAY;
      pen.lineWidth=3;
      pen.stroke();
      for(let i=0;i<3;i++) {
        const rise=(t*.35+i/3)%1, size=8+rise*10, x=104+rise*34+Math.sin(rise*7)*4, y=44-rise*42;
        pen.globalAlpha=1-rise**3;
        stroke([[x,y],[x+size,y],[x,y+size],[x+size,y+size]],size/5);
        pen.globalAlpha=1;
      }
    },
    zipped(t) {
      for(const side of [-1,1]) eye(80+side*44,50,27,27,{top:blinks(t,5)?41:36});
      stroke([[50,101],[108,101]],4);
      for(let i=0;i<6;i++) stroke([[55+i*10,94],[55+i*10,108]],4);
      box(112,96+Math.sin(t*1.3)*2,8,11,AMBER);
    },
    lost(t) {
      const glance=Math.sin(t*1.1)*12;
      for(const side of [-1,1]) {
        const x=80+side*42+glance;
        if(blinks(t,3.1)) closed(x,56,21,AMBER);
        else eye(x,54,22,23,{top:15,slope:side*.3,color:AMBER});
      }
      mouth(80,106,14,-6,0,4,AMBER);
    },
    // Wide eyes that lag behind the hand, and a small round mouth.
    carried(t,{look}) {
      for(const side of [-1,1]) {
        eye(80+side*42,50,27,30);
        eye(80+side*42+look.x*13,50+look.y*14,10,11,{color:SCREEN});
      }
      eye(80,103,8,9+Math.sin(t*18)*1.5);
      eye(80,103,4,5+Math.sin(t*18)*1.5,{color:SCREEN});
    },
  };

  // `level` runs from 0 to 1, and `look` is where the pointer is, from -1 to 1 each way.
  return function paint(face,t,{level=0,look={x:0,y:0,near:false}}={}) {
    pen.clearRect(0,0,FACE_WIDTH,FACE_HEIGHT);
    (faces[face]??faces.unimpressed)(t,{level:clamp(level),look});
  };
}
