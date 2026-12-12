// Full-screen figure viewer for the document reader ("minimalist darkroom gallery").
import {useEffect,useId,useLayoutEffect,useRef,useState} from 'react';
import type {PointerEvent as ReactPointerEvent} from 'react';
import Icon from './Icon';
import {t} from './i18n';
import {imageExtension,imageFilename,type DocumentImageInfo,type DocumentImagePaperMeta} from './documentImageMeta';
import {copyImageToClipboard,copyText,downloadImage,canCopyImage} from './documentImageActions';
import './documentImageViewer.css';

export type Backdrop='white'|'gray'|'dark';
type View={mode:'fit'|'free';scale:number;x:number;y:number;turns:number;animate:boolean};
type Feedback={kind:'busy'|'ok'|'error';text:string};
type Gesture={startX:number;startY:number;originX:number;originY:number;empty:boolean;moved:boolean;pinch?:{distance:number;scale:number}};

export const MIN_ZOOM=0.25,MAX_ZOOM=8,MAX_FIT=2,ZOOM_STEP=1.25;
const backdropKey='cirdc.image-viewer.backdrop';
const backdrops:Array<[Backdrop,string]>=[['white','白底'],['gray','浅灰'],['dark','深色']];
const initialView:View={mode:'fit',scale:1,x:0,y:0,turns:0,animate:false};
const clamp=(value:number,min:number,max:number)=>Math.min(max,Math.max(min,value));

function storedBackdrop():Backdrop{
 try{const value=localStorage.getItem(backdropKey);if(value==='white'||value==='gray'||value==='dark')return value;}catch{/* storage unavailable */}
 return 'white';
}

/** Fit scale for an image (already rotated) inside the free area; small figures grow up to `MAX_FIT`. */
export function fitScale(width:number,height:number,areaWidth:number,areaHeight:number){
 if(!(width>0&&height>0&&areaWidth>0&&areaHeight>0))return 1;
 return Math.min(MAX_FIT,areaWidth/width,areaHeight/height);
}

export default function DocumentImageViewer({images,initialIndex,meta,trigger,onClose}:{images:DocumentImageInfo[];initialIndex:number;meta?:DocumentImagePaperMeta;trigger?:HTMLElement|null;onClose:()=>void}){
 const total=images.length;
 const [index,setIndex]=useState(()=>clamp(initialIndex,0,Math.max(0,total-1)));
 const image=images[index];
 const [view,setView]=useState<View>(initialView);
 const [natural,setNatural]=useState({w:image?.width||0,h:image?.height||0});
 const [stage,setStage]=useState({w:0,h:0}),[insets,setInsets]=useState({top:60,bottom:76});
 const [backdrop,setBackdrop]=useState<Backdrop>(storedBackdrop);
 const [captionOpen,setCaptionOpen]=useState(false);
 const [feedback,setFeedback]=useState<Feedback|null>(null);
 const [dragging,setDragging]=useState(false);
 const titleId=useId(),captionId=useId(),helpId=useId();
 const dialog=useRef<HTMLDialogElement>(null),stageElement=useRef<HTMLDivElement>(null),picture=useRef<HTMLImageElement>(null);
 const closeButton=useRef<HTMLButtonElement>(null),topBar=useRef<HTMLDivElement>(null),dock=useRef<HTMLDivElement>(null);
 const feedbackTimer=useRef<ReturnType<typeof setTimeout>|undefined>(undefined);
 const pointers=useRef(new Map<number,{x:number;y:number}>()),gesture=useRef<Gesture|null>(null);
 const closeCallback=useRef(onClose);closeCallback.current=onClose;

 const rotated=view.turns%2!==0;
 const rw=rotated?natural.h:natural.w,rh=rotated?natural.w:natural.h;
 const sidePad=stage.w<640?12:total>1?72:32;
 const fit=fitScale(rw,rh,stage.w-sidePad*2,stage.h-insets.top-insets.bottom-24);
 const scale=view.mode==='fit'?fit:view.scale;
 const centerY=(insets.top-insets.bottom)/2;
 const metrics=useRef({fit,scale,rw,rh,stage,centerY});metrics.current={fit,scale,rw,rh,stage,centerY};
 const filename=image?imageFilename(meta,image.label,index,total,imageExtension(null,image.src)):'';
 const label=image?.label?.display||t('图片 {n}',{n:String(index+1)});

 function clampOffset(x:number,y:number,next:number){
  const m=metrics.current,width=m.rw*next,height=m.rh*next;
  const limitX=width>m.stage.w?(width-m.stage.w)/2+40:0,limitY=height>m.stage.h?(height-m.stage.h)/2+40:0;
  return {x:clamp(x,-limitX,limitX),y:clamp(y,-limitY,limitY)};
 }
 /** Zooms around `anchor` (pixels from the figure's resting centre) so the point under it stays put. */
 function zoom(target:(current:number)=>number,anchor={x:0,y:0},animate=true){
  setView(previous=>{
   const m=metrics.current,current=previous.mode==='fit'?m.fit:previous.scale;
   const next=clamp(target(current),Math.min(MIN_ZOOM,m.fit),MAX_ZOOM),ratio=next/current;
   const x=previous.mode==='fit'?0:previous.x,y=previous.mode==='fit'?0:previous.y;
   const offset=clampOffset(anchor.x-(anchor.x-x)*ratio,anchor.y-(anchor.y-y)*ratio,next);
   return {...previous,mode:'free',scale:next,...offset,animate};
  });
 }
 const fitToScreen=()=>setView(previous=>({...previous,mode:'fit',x:0,y:0,animate:true}));
 const actualSize=()=>setView(previous=>({...previous,mode:'free',scale:1,x:0,y:0,animate:true}));
 const rotate=()=>setView(previous=>({...previous,turns:previous.turns+1,x:0,y:0,animate:true}));
 function toggleZoom(anchor?:{x:number;y:number}){
  const m=metrics.current;
  if(view.mode==='fit'){const target=m.fit<0.995?1:Math.min(MAX_ZOOM,Math.max(2,m.fit*2));zoom(()=>target,target===1?undefined:anchor);}
  else fitToScreen();
 }
 function go(step:number){
  const next=index+step;if(next<0||next>=total)return;
  setIndex(next);setView(initialView);setNatural({w:images[next].width||0,h:images[next].height||0});setDragging(false);
 }
 function notify(value:Feedback|null,duration=0){
  clearTimeout(feedbackTimer.current);setFeedback(value);
  if(value&&duration)feedbackTimer.current=setTimeout(()=>setFeedback(null),duration);
 }
 function chooseBackdrop(value:Backdrop){setBackdrop(value);try{localStorage.setItem(backdropKey,value);}catch{/* storage unavailable */}}
 async function download(){
  if(!image||feedback?.kind==='busy')return;
  notify({kind:'busy',text:t('正在下载…')});
  try{const name=await downloadImage(image.src,extension=>imageFilename(meta,image.label,index,total,extension));notify({kind:'ok',text:t('已开始下载：{name}',{name})},3200);}
  catch{notify({kind:'error',text:t('图片下载失败，请稍后重试。')},5000);}
 }
 async function copyImage(){
  if(!image||feedback?.kind==='busy')return;
  if(!canCopyImage()){notify({kind:'error',text:t('当前浏览器不支持复制图片，请改用下载。')},5000);return;}
  notify({kind:'busy',text:t('正在复制图片…')});
  try{await copyImageToClipboard(image.src,{width:picture.current?.naturalWidth||natural.w,height:picture.current?.naturalHeight||natural.h});notify({kind:'ok',text:t('已复制图片')},2400);}
  catch{notify({kind:'error',text:t('复制图片失败，浏览器可能拒绝了剪贴板访问，请改用下载。')},5000);}
 }
 async function copyCaption(){
  if(!image?.caption)return;
  try{await copyText(image.caption);notify({kind:'ok',text:t('已复制图注')},2400);}
  catch{notify({kind:'error',text:t('复制图注失败，请手动选择文字复制。')},5000);}
 }
 const actions=useRef({go,zoom,fitToScreen,actualSize,rotate});actions.current={go,zoom,fitToScreen,actualSize,rotate};

 // Modal lifetime: top layer, page scroll lock, focus on open and back to the clicked figure on close.
 useEffect(()=>{
  const box=dialog.current;if(!box)return;
  const opener=document.activeElement instanceof HTMLElement?document.activeElement:null,overflow=document.body.style.overflow;
  if(!box.open){if(typeof box.showModal==='function')box.showModal();else box.setAttribute('open','');}
  document.body.style.overflow='hidden';closeButton.current?.focus({preventScroll:true});
  return()=>{
   clearTimeout(feedbackTimer.current);
   if(box.open){if(typeof box.close==='function')box.close();else box.removeAttribute('open');}
   document.body.style.overflow=overflow;
   const target=trigger?.isConnected?trigger:opener?.isConnected?opener:null;
   if(target){if(target instanceof HTMLImageElement&&!target.hasAttribute('tabindex'))target.tabIndex=-1;target.focus({preventScroll:true});}
  };
 },[]);
 // Keyboard shortcuts; modified keys stay with the browser.
 useEffect(()=>{
  const keydown=(event:KeyboardEvent)=>{
   if(event.ctrlKey||event.metaKey||event.altKey)return;
   const a=actions.current;
   switch(event.key){
    case 'ArrowLeft':a.go(-1);break;
    case 'ArrowRight':a.go(1);break;
    case '+':case '=':a.zoom(current=>current*ZOOM_STEP);break;
    case '-':case '_':a.zoom(current=>current/ZOOM_STEP);break;
    case '0':a.fitToScreen();break;
    case '1':a.actualSize();break;
    case 'r':case 'R':a.rotate();break;
    case 'Escape':closeCallback.current();break;
    default:return;
   }
   event.preventDefault();event.stopPropagation();
  };
  document.addEventListener('keydown',keydown,true);
  return()=>document.removeEventListener('keydown',keydown,true);
 },[]);
 // Stage size and the space taken by the floating bars.
 useLayoutEffect(()=>{
  const measure=()=>{
   const box=stageElement.current;
   const w=box?.clientWidth||window.innerWidth,h=box?.clientHeight||window.innerHeight;
   setStage(previous=>previous.w===w&&previous.h===h?previous:{w,h});
   const top=topBar.current?.offsetHeight||60,bottom=dock.current?(dock.current.offsetHeight||76):76;
   setInsets(previous=>previous.top===top&&previous.bottom===bottom?previous:{top,bottom});
  };
  measure();
  const observer=typeof ResizeObserver==='undefined'?undefined:new ResizeObserver(measure);
  for(const node of [stageElement.current,topBar.current,dock.current])if(node)observer?.observe(node);
  window.addEventListener('resize',measure);
  return()=>{observer?.disconnect();window.removeEventListener('resize',measure);};
 },[]);
 // Wheel zoom needs a non-passive listener to keep the page from scrolling.
 useEffect(()=>{
  const box=stageElement.current;if(!box)return;
  const wheel=(event:WheelEvent)=>{
   event.preventDefault();
   const unit=event.deltaMode===1?16:event.deltaMode===2?metrics.current.stage.h:1;
   const delta=clamp(event.deltaY*unit,-160,160);if(!delta)return;
   actions.current.zoom(current=>current*Math.exp(-delta*(event.ctrlKey?0.01:0.0022)),anchorAt(event.clientX,event.clientY),false);
  };
  box.addEventListener('wheel',wheel,{passive:false});
  return()=>box.removeEventListener('wheel',wheel);
 },[]);

 function anchorAt(clientX:number,clientY:number){
  const box=stageElement.current?.getBoundingClientRect();if(!box||!box.width)return {x:0,y:0};
  return {x:clientX-box.left-box.width/2,y:clientY-box.top-box.height/2-metrics.current.centerY};
 }
 function pointerDown(event:ReactPointerEvent<HTMLDivElement>){
  if(event.pointerType==='mouse'&&event.button!==0)return;
  const empty=event.target===event.currentTarget,onImage=event.target===picture.current;
  if(!empty&&!onImage)return;
  event.currentTarget.setPointerCapture?.(event.pointerId);
  pointers.current.set(event.pointerId,{x:event.clientX,y:event.clientY});
  if(pointers.current.size===1){
   gesture.current={startX:event.clientX,startY:event.clientY,originX:view.mode==='fit'?0:view.x,originY:view.mode==='fit'?0:view.y,empty,moved:false};
  }else if(gesture.current){
   const [a,b]=[...pointers.current.values()];
   gesture.current={...gesture.current,empty:false,moved:true,pinch:{distance:Math.hypot(a.x-b.x,a.y-b.y)||1,scale:metrics.current.scale}};
  }
 }
 function pointerMove(event:ReactPointerEvent<HTMLDivElement>){
  if(!pointers.current.has(event.pointerId))return;
  pointers.current.set(event.pointerId,{x:event.clientX,y:event.clientY});
  const g=gesture.current;if(!g)return;
  if(g.pinch&&pointers.current.size>=2){
   const [a,b]=[...pointers.current.values()],ratio=Math.hypot(a.x-b.x,a.y-b.y)/g.pinch.distance,start=g.pinch.scale;
   zoom(()=>start*ratio,anchorAt((a.x+b.x)/2,(a.y+b.y)/2),false);return;
  }
  const dx=event.clientX-g.startX,dy=event.clientY-g.startY;
  if(!g.moved&&Math.hypot(dx,dy)>4){g.moved=true;setDragging(true);}
  if(!g.moved)return;
  const m=metrics.current;
  if(m.rw*m.scale<=m.stage.w&&m.rh*m.scale<=m.stage.h)return;
  const next=m.scale,offset=clampOffset(g.originX+dx,g.originY+dy,next);
  setView(previous=>({...previous,mode:'free',scale:next,...offset,animate:false}));
 }
 function pointerEnd(event:ReactPointerEvent<HTMLDivElement>){
  if(!pointers.current.delete(event.pointerId))return;
  if(event.currentTarget.hasPointerCapture?.(event.pointerId))event.currentTarget.releasePointerCapture(event.pointerId);
  const g=gesture.current;
  if(pointers.current.size===0){
   gesture.current=null;setDragging(false);
   // Only a press and release on the empty stage, without dragging, dismisses the viewer.
   if(g?.empty&&!g.moved&&event.type==='pointerup')closeCallback.current();
  }else if(g?.pinch){
   const [rest]=[...pointers.current.values()];
   gesture.current={startX:rest.x,startY:rest.y,originX:view.x,originY:view.y,empty:false,moved:true};
  }
 }

 if(!image)return null;
 const zoomPercent=Math.round(scale*100);
 const transform=`translate(-50%,-50%) translate(${view.mode==='fit'?0:view.x}px,${(view.mode==='fit'?0:view.y)+centerY}px) rotate(${view.turns*90}deg)`;
 const pannable=rw*scale>stage.w||rh*scale>stage.h;
 return <dialog ref={dialog} className="doc-viewer" data-backdrop={backdrop} aria-labelledby={titleId} aria-describedby={helpId}
  onCancel={event=>{event.preventDefault();closeCallback.current();}}>
  <div ref={stageElement} className={'doc-viewer-stage'+(pannable?' is-pannable':'')+(dragging?' is-dragging':'')} data-testid="doc-viewer-stage"
   onPointerDown={pointerDown} onPointerMove={pointerMove} onPointerUp={pointerEnd} onPointerCancel={pointerEnd}>
   <img ref={picture} key={image.src} className={'doc-viewer-image'+(view.animate&&!dragging?' is-animated':'')} src={image.src} alt={image.alt||image.caption||label} draggable={false}
    style={{width:(natural.w*scale||undefined),height:(natural.h*scale||undefined),transform}}
    onLoad={event=>{const node=event.currentTarget;if(node.naturalWidth>0&&(node.naturalWidth!==natural.w||node.naturalHeight!==natural.h))setNatural({w:node.naturalWidth,h:node.naturalHeight});}}
    onDoubleClick={event=>{event.preventDefault();toggleZoom(anchorAt(event.clientX,event.clientY));}}/>
  </div>
  <div ref={topBar} className="doc-viewer-top">
   <h2 id={titleId} className="doc-viewer-heading" title={filename}><span className="doc-viewer-label">{label}</span>{total>1&&<span className="doc-viewer-count">{index+1} / {total}</span>}</h2>
   <p id={helpId} className="sr-only">{t('快捷键：←/→ 切换，+/- 缩放，0 适应屏幕，1 原始尺寸，R 旋转，Esc 关闭')}</p>
   <div className="doc-viewer-actions">
    <div className="doc-viewer-segmented" role="group" aria-label={t('背景')}>
     {backdrops.map(([value,name])=><button type="button" key={value} aria-pressed={backdrop===value} onClick={()=>chooseBackdrop(value)}><span className={'doc-viewer-swatch is-'+value} aria-hidden="true"/><span className="doc-viewer-text">{t(name)}</span></button>)}
    </div>
    <button type="button" className="doc-viewer-action" aria-label={t('复制图片')} title={t('复制图片')} onClick={()=>void copyImage()}><Icon name="copy"/><span className="doc-viewer-text">{t('复制图片')}</span></button>
    <button type="button" className="doc-viewer-action" aria-label={t('下载图片：{name}',{name:filename})} title={filename} onClick={()=>void download()}><Icon name="download"/><span className="doc-viewer-text">{t('下载')}</span></button>
    <button ref={closeButton} type="button" className="doc-viewer-action doc-viewer-close" aria-label={t('关闭')} title={t('关闭') + ' (Esc)'} onClick={()=>closeCallback.current()}><Icon name="close"/></button>
   </div>
  </div>
  {feedback&&<p className={'doc-viewer-feedback is-'+feedback.kind} role={feedback.kind==='error'?'alert':'status'}>{feedback.text}</p>}
  {total>1&&<>
   <button type="button" className="doc-viewer-nav is-prev" aria-label={t('上一张')} title={t('上一张')+' (←)'} disabled={index===0} onClick={()=>go(-1)}><Icon name="left"/></button>
   <button type="button" className="doc-viewer-nav is-next" aria-label={t('下一张')} title={t('下一张')+' (→)'} disabled={index===total-1} onClick={()=>go(1)}><Icon name="right"/></button>
  </>}
  <div ref={dock} className="doc-viewer-dock">
   <div className="doc-viewer-pill" role="group" aria-label={t('图片缩放与旋转')}>
    <button type="button" aria-label={t('缩小')} title={t('缩小')+' (-)'} disabled={scale<=Math.min(MIN_ZOOM,fit)+1e-3} onClick={()=>zoom(current=>current/ZOOM_STEP)}><Icon name="zoomOut"/></button>
    <span className="doc-viewer-zoom" aria-label={t('当前缩放 {n}%',{n:String(zoomPercent)})}>{zoomPercent}%</span>
    <button type="button" aria-label={t('放大')} title={t('放大')+' (+)'} disabled={scale>=MAX_ZOOM-1e-3} onClick={()=>zoom(current=>current*ZOOM_STEP)}><Icon name="zoomIn"/></button>
    <span className="doc-viewer-divider" aria-hidden="true"/>
    <button type="button" aria-label={t('适应屏幕')} title={t('适应屏幕')+' (0)'} aria-pressed={view.mode==='fit'} onClick={fitToScreen}><Icon name="fit"/></button>
    <button type="button" className="doc-viewer-one" aria-label={t('原始尺寸 1:1')} title={t('原始尺寸 1:1')+' (1)'} aria-pressed={view.mode==='free'&&Math.abs(view.scale-1)<1e-3} onClick={actualSize}>1:1</button>
    <button type="button" aria-label={t('顺时针旋转 90°')} title={t('顺时针旋转 90°')+' (R)'} onClick={rotate}><Icon name="rotate"/></button>
   </div>
   {!!image.caption&&<div className={'doc-viewer-caption'+(captionOpen?' is-open':'')}>
    <button type="button" className="doc-viewer-caption-toggle" aria-expanded={captionOpen} aria-controls={captionId} aria-label={captionOpen?t('收起图注'):t('展开图注')} title={captionOpen?t('收起图注'):t('展开图注')} onClick={()=>setCaptionOpen(value=>!value)}><Icon name="down"/></button>
    <p id={captionId} className="doc-viewer-caption-text">{image.caption}</p>
    <button type="button" className="doc-viewer-caption-copy" aria-label={t('复制图注')} title={t('复制图注')} onClick={()=>void copyCaption()}><Icon name="copy"/><span className="doc-viewer-text">{t('复制图注')}</span></button>
   </div>}
  </div>
 </dialog>;
}
