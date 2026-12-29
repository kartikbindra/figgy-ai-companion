// Where the pet stands and where his speech bubble fits. Kept apart from Electron so that it can be tested.
export const SIZES={small:120,medium:160,large:220};
export const HATS=['sprout','top hat','beanie'];
export const BUBBLE={width:270,height:190};
const CONTROLS=46, MARGIN=8;

export function readPlace(read) {
  const place={x:null,y:null,size:'medium',hat:'sprout'};
  try {
    const saved=JSON.parse(read());
    if(Number.isFinite(saved.x)&&Number.isFinite(saved.y)) Object.assign(place,{x:saved.x,y:saved.y});
    if(Object.hasOwn(SIZES,saved.size)) place.size=saved.size;
    if(HATS.includes(saved.hat)) place.hat=saved.hat;
  } catch { /* No saved place yet. */ }
  return place;
}

function nearest({x,y},size,areas) {
  const gap=area=>{
    const middleX=x+size/2, middleY=y+size/2;
    return Math.hypot(Math.max(area.x-middleX,0,middleX-area.x-area.width),Math.max(area.y-middleY,0,middleY-area.y-area.height));
  };
  return areas.reduce((best,area)=>gap(area)<gap(best)?area:best);
}

// Keeps all of him on a screen. With no saved place he starts at the bottom right of the main one.
export function clampPet(place,size,areas) {
  const placed=place.x!==null&&place.y!==null;
  const area=placed?nearest(place,size,areas):areas[0];
  const x=placed?place.x:area.x+area.width-size-24, y=placed?place.y:area.y+area.height-size-CONTROLS;
  return {x:Math.round(Math.min(area.x+area.width-size,Math.max(area.x,x))),
    y:Math.round(Math.min(area.y+area.height-size,Math.max(area.y,y)))};
}

// The window has room for a bubble on every side, so it never has to jump when the bubble moves to the other side of him.
export function layoutPet({x,y},size,areas) {
  // A bubble starts over his far ear, so it sticks out by its own width less most of his. Windows blends every see-through
  // pixel each time he moves, so no more room than that.
  const area=nearest({x,y},size,areas), side=Math.max(70,Math.round(BUBBLE.width+12-size*.92)), room=BUBBLE.height+CONTROLS;
  const middle=x+size/2;
  return {
    bounds:{x:x-side,y:y-room,width:size+side*2,height:size+room*2},
    bubble:{
      vertical:y-area.y>=BUBBLE.height+MARGIN?'above':'below',
      horizontal:middle-BUBBLE.width/2<area.x+MARGIN?'right':middle+BUBBLE.width/2>area.x+area.width-MARGIN?'left':'middle',
      controls:area.y+area.height-y-size>=CONTROLS?'below':'above',
    },
  };
}
