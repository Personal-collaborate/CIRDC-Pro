// @vitest-environment jsdom
import {act,useState} from 'react';
import {createRoot,type Root} from 'react-dom/client';
import {afterEach,beforeEach,expect,test,vi} from 'vitest';
import {setLanguage} from '../src/i18n';
import DocumentImageViewer from '../src/DocumentImageViewer';
import {DocumentReader} from '../src/DocumentReader';
import {figureLabel,type DocumentImageInfo,type DocumentImagePaperMeta} from '../src/documentImageMeta';

let host:HTMLDivElement,root:Root;
const restores:Array<()=>void>=[];
function define(target:object,key:string,descriptor:PropertyDescriptor){
 const previous=Object.getOwnPropertyDescriptor(target,key);
 Object.defineProperty(target,key,{configurable:true,...descriptor});
 restores.push(()=>{if(previous)Object.defineProperty(target,key,previous);else delete (target as any)[key];});
}

beforeEach(()=>{
 setLanguage('zh',false);localStorage.clear();document.body.style.overflow='';
 vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT',true);
 vi.stubGlobal('matchMedia',()=>({matches:true,addEventListener:vi.fn(),removeEventListener:vi.fn()}));
 vi.stubGlobal('requestAnimationFrame',()=>0);vi.stubGlobal('cancelAnimationFrame',()=>{});
 host=document.createElement('div');document.body.append(host);root=createRoot(host);
});
afterEach(async()=>{
 await act(async()=>root.unmount());host.remove();
 while(restores.length)restores.pop()!();
 vi.unstubAllGlobals();vi.restoreAllMocks();
});

const meta:DocumentImagePaperMeta={source:'ieee',year:2024,venue:'JSSC',id:'10452312',title:'A Low-Power SAR ADC With Dynamic Comparator'};
const images:DocumentImageInfo[]=[
 {src:'/api/assets/1.png',alt:'',caption:'Fig. 1. System overview.',label:figureLabel('Fig. 1'),width:2000,height:1000},
 {src:'/api/assets/2.png',alt:'',caption:'Fig. 2. Comparator schematic with a long explanation of every block.',label:figureLabel('Fig. 2'),width:2000,height:1000},
 {src:'/api/assets/3.png',alt:'',caption:'',label:null,width:400,height:300},
];

function Harness({start=0,trigger,onClose}:{start?:number;trigger:HTMLElement;onClose?:()=>void}){
 const [open,setOpen]=useState(true);
 return open?<DocumentImageViewer images={images} initialIndex={start} meta={meta} trigger={trigger} onClose={()=>{onClose?.();setOpen(false);}}/>:null;
}
async function renderViewer(start=1,onClose=vi.fn()){
 let trigger=document.getElementById('trigger');
 if(!trigger){trigger=document.createElement('img');trigger.id='trigger';trigger.setAttribute('src','/api/assets/2.png');trigger.setAttribute('alt','');document.body.append(trigger);restores.push(()=>trigger!.remove());}
 await act(async()=>root.render(<Harness start={start} trigger={trigger} onClose={onClose}/>));
 return onClose;
}
const $=<T extends Element=HTMLElement>(selector:string)=>document.querySelector<T>(selector);
const button=(label:string)=>{const node=$<HTMLButtonElement>(`.doc-viewer button[aria-label="${label}"]`);if(!node)throw Error('missing button '+label);return node;};
const zoomText=()=>$('.doc-viewer-zoom')?.textContent;
const transform=()=>$<HTMLImageElement>('.doc-viewer-image')!.style.transform;
async function click(node:Element){await act(async()=>{(node as HTMLElement).click();});}
async function key(value:string,init:KeyboardEventInit={}){await act(async()=>{document.dispatchEvent(new KeyboardEvent('keydown',{key:value,bubbles:true,cancelable:true,...init}));});}
function pointer(type:string,x:number,y:number,id=1){
 const event=new MouseEvent(type,{bubbles:true,cancelable:true,clientX:x,clientY:y,button:0});
 Object.defineProperties(event,{pointerId:{value:id},pointerType:{value:'mouse'}});
 return event;
}
async function drag(start:Element,from:[number,number],to:[number,number],end:Element=start){
 await act(async()=>{start.dispatchEvent(pointer('pointerdown',...from));});
 await act(async()=>{start.dispatchEvent(pointer('pointermove',...to));});
 await act(async()=>{end.dispatchEvent(pointer('pointerup',...to));});
}

test('the viewer opens on the clicked figure with label, counter, filename hint and locked scrolling',async()=>{
 await renderViewer(1);
 const dialog=$<HTMLDialogElement>('dialog.doc-viewer')!;
 expect(dialog.hasAttribute('open')).toBe(true);
 expect($('.doc-viewer-label')?.textContent).toBe('Fig. 2');
 expect($('.doc-viewer-count')?.textContent).toBe('2 / 3');
 expect($('.doc-viewer-heading')?.getAttribute('title')).toBe('2024_JSSC_LowPower_SAR_ADC_Fig2.png');
 expect(button('下载图片：2024_JSSC_LowPower_SAR_ADC_Fig2.png').title).toBe('2024_JSSC_LowPower_SAR_ADC_Fig2.png');
 expect(document.body.style.overflow).toBe('hidden');
 expect(document.activeElement).toBe(button('关闭'));
 expect(dialog.getAttribute('aria-labelledby')).toBe($('.doc-viewer-heading')!.id);
});

test('arrows and keys move between figures, stop at the ends and reset zoom and rotation',async()=>{
 await renderViewer(0);
 expect(button('上一张').disabled).toBe(true);
 await key('r');await key('+');
 expect(transform()).toContain('rotate(90deg)');
 await click(button('下一张'));
 expect($('.doc-viewer-count')?.textContent).toBe('2 / 3');
 expect(transform()).toContain('rotate(0deg)');
 expect(button('适应屏幕').getAttribute('aria-pressed')).toBe('true');
 await key('ArrowRight');
 expect($('.doc-viewer-count')?.textContent).toBe('3 / 3');
 expect($('.doc-viewer-label')?.textContent).toBe('图片 3');
 expect($('.doc-viewer-heading')?.getAttribute('title')).toBe('2024_JSSC_LowPower_SAR_ADC_img03.png');
 expect(button('下一张').disabled).toBe(true);
 await key('ArrowRight');
 expect($('.doc-viewer-count')?.textContent).toBe('3 / 3');
 await key('ArrowLeft');
 expect($('.doc-viewer-count')?.textContent).toBe('2 / 3');
});

test('zoom buttons, wheel, keys, fit, 1:1 and double-click share one clamped scale',async()=>{
 await renderViewer(1);
 // 2000×1000 in a 1024×768 window: (1024-144)/2000 = 44%.
 expect(zoomText()).toBe('44%');
 await click(button('放大'));expect(zoomText()).toBe('55%');
 await key('-');expect(zoomText()).toBe('44%');
 await key('=');expect(zoomText()).toBe('55%');
 await key('1');expect(zoomText()).toBe('100%');
 expect(button('原始尺寸 1:1').getAttribute('aria-pressed')).toBe('true');
 await key('0');expect(zoomText()).toBe('44%');
 const stage=$('.doc-viewer-stage')!;
 await act(async()=>{stage.dispatchEvent(new WheelEvent('wheel',{deltaY:-100,bubbles:true,cancelable:true}));});
 expect(Number.parseInt(zoomText()!)).toBeGreaterThan(44);
 for(let i=0;i<40;i++)await act(async()=>{stage.dispatchEvent(new WheelEvent('wheel',{deltaY:-160,bubbles:true,cancelable:true}));});
 expect(zoomText()).toBe('800%');
 expect(button('放大').disabled).toBe(true);
 for(let i=0;i<60;i++)await key('-');
 expect(zoomText()).toBe('25%');
 expect(button('缩小').disabled).toBe(true);
 await key('0');
 const picture=$('.doc-viewer-image')!;
 await act(async()=>{picture.dispatchEvent(new MouseEvent('dblclick',{bubbles:true}));});
 expect(zoomText()).toBe('100%');
 await act(async()=>{picture.dispatchEvent(new MouseEvent('dblclick',{bubbles:true}));});
 expect(zoomText()).toBe('44%');
});

test('small figures double-click from fit to 200% and modified shortcuts are ignored',async()=>{
 await renderViewer(2);
 // 400×300 fits above 100%, capped at the 200% fit limit.
 expect(zoomText()).toBe('200%');
 await key('+',{ctrlKey:true});await key('r',{metaKey:true});await key('1',{altKey:true});
 expect(zoomText()).toBe('200%');expect(transform()).toContain('rotate(0deg)');
 await key('1');expect(zoomText()).toBe('100%');
 await key('0');
 await act(async()=>{$('.doc-viewer-image')!.dispatchEvent(new MouseEvent('dblclick',{bubbles:true}));});
 expect(zoomText()).toBe('400%');
});

test('rotation turns clockwise and fit uses the swapped width and height',async()=>{
 await renderViewer(1);
 await click(button('顺时针旋转 90°'));
 expect(transform()).toContain('rotate(90deg)');
 // Rotated 1000×2000 in the free height (768-60-76-24=608): 30%.
 expect(zoomText()).toBe('30%');
 await key('R');expect(transform()).toContain('rotate(180deg)');expect(zoomText()).toBe('44%');
 await key('r');await key('r');expect(transform()).toContain('rotate(360deg)');
});

test('dragging pans an enlarged figure without closing the viewer',async()=>{
 const onClose=await renderViewer(1);
 await key('1');
 const picture=$('.doc-viewer-image')!,stage=$('.doc-viewer-stage')!;
 await drag(picture,[100,100],[160,130],stage);
 // Resting centre sits (60-76)/2 = -8px above the stage middle.
 expect(transform()).toContain('translate(60px,22px)');
 expect(onClose).not.toHaveBeenCalled();
 await drag(stage,[10,10],[80,60]);
 expect(onClose).not.toHaveBeenCalled();
 expect($('dialog.doc-viewer')).not.toBeNull();
});

test('only a still press on the empty stage, Escape or Close dismisses the viewer and focus returns',async()=>{
 const onClose=await renderViewer(1);
 const stage=$('.doc-viewer-stage')!,picture=$('.doc-viewer-image')!;
 await drag(stage,[10,10],[40,10]);
 await drag(picture,[100,100],[101,100],stage);
 expect(onClose).not.toHaveBeenCalled();
 await drag(stage,[10,10],[11,11]);
 expect(onClose).toHaveBeenCalledTimes(1);
 expect($('dialog.doc-viewer')).toBeNull();
 expect(document.activeElement).toBe($('#trigger'));
 expect(document.body.style.overflow).toBe('');
});

test('Escape and the Close button close the viewer',async()=>{
 let onClose=await renderViewer(1);
 await key('Escape');
 expect(onClose).toHaveBeenCalledTimes(1);expect($('dialog.doc-viewer')).toBeNull();
 await act(async()=>root.render(<></>));
 onClose=await renderViewer(0);
 await click(button('关闭'));
 expect(onClose).toHaveBeenCalledTimes(1);expect($('dialog.doc-viewer')).toBeNull();
});

test('the backdrop switcher changes the mat behind the figure and remembers the choice',async()=>{
 await renderViewer(1);
 const dialog=$('dialog.doc-viewer')!;
 expect(dialog.dataset.backdrop).toBe('white');
 const [white,gray,dark]=[...document.querySelectorAll<HTMLButtonElement>('.doc-viewer-segmented button')];
 expect(white.getAttribute('aria-pressed')).toBe('true');
 await click(dark);
 expect(dialog.dataset.backdrop).toBe('dark');expect(dark.getAttribute('aria-pressed')).toBe('true');expect(white.getAttribute('aria-pressed')).toBe('false');
 expect(localStorage.getItem('cirdc.image-viewer.backdrop')).toBe('dark');
 await click(gray);expect(dialog.dataset.backdrop).toBe('gray');
 expect(document.querySelector('.doc-viewer-segmented')?.textContent).toBe('白底浅灰深色');
});

test('the caption bar expands, collapses and copies the caption',async()=>{
 const writeText=vi.fn(async()=>{});
 define(navigator,'clipboard',{value:{writeText}});
 await renderViewer(1);
 const toggle=button('展开图注');
 expect(toggle.getAttribute('aria-expanded')).toBe('false');
 expect($('.doc-viewer-caption-text')?.textContent).toBe(images[1].caption);
 await click(toggle);
 expect(button('收起图注').getAttribute('aria-expanded')).toBe('true');
 expect($('.doc-viewer-caption')?.classList.contains('is-open')).toBe(true);
 await click(button('复制图注'));
 expect(writeText).toHaveBeenCalledWith(images[1].caption);
 expect($('.doc-viewer-feedback')?.textContent).toBe('已复制图注');
 await key('ArrowRight');
 expect($('.doc-viewer-caption')).toBeNull();
});

test('download fetches the image and saves it with the formatted name and MIME extension',async()=>{
 const blob=new Blob(['x'],{type:'image/jpeg'});
 const fetchMock=vi.fn(async()=>({ok:true,blob:async()=>blob}));
 vi.stubGlobal('fetch',fetchMock);
 const created=vi.fn(()=>'blob:viewer'),revoked=vi.fn();
 define(URL,'createObjectURL',{value:created});define(URL,'revokeObjectURL',{value:revoked});
 const saved:Array<{download:string;href:string}>=[];
 vi.spyOn(HTMLAnchorElement.prototype,'click').mockImplementation(function(this:HTMLAnchorElement){saved.push({download:this.download,href:this.href});});
 vi.useFakeTimers({toFake:['setTimeout','clearTimeout']});
 try{
  await renderViewer(1);
  await click(button('下载图片：2024_JSSC_LowPower_SAR_ADC_Fig2.png'));
  await act(async()=>{await Promise.resolve();});
  expect(fetchMock).toHaveBeenCalledWith('/api/assets/2.png',{credentials:'same-origin'});
  expect(created).toHaveBeenCalledWith(blob);
  expect(saved).toEqual([{download:'2024_JSSC_LowPower_SAR_ADC_Fig2.jpg',href:'blob:viewer'}]);
  expect(document.querySelector('a[download]')).toBeNull();
  expect($('.doc-viewer-feedback')?.textContent).toBe('已开始下载：2024_JSSC_LowPower_SAR_ADC_Fig2.jpg');
  await act(async()=>{vi.advanceTimersByTime(1000);});
  expect(revoked).toHaveBeenCalledWith('blob:viewer');
 }finally{vi.useRealTimers();}
});

test('a failed download shows a clear error',async()=>{
 vi.stubGlobal('fetch',vi.fn(async()=>({ok:false,blob:async()=>new Blob()})));
 await renderViewer(0);
 await click(button('下载图片：2024_JSSC_LowPower_SAR_ADC_Fig1.png'));
 await act(async()=>{await Promise.resolve();});
 const feedback=$('.doc-viewer-feedback')!;
 expect(feedback.getAttribute('role')).toBe('alert');
 expect(feedback.textContent).toBe('图片下载失败，请稍后重试。');
});

test('copy image writes a PNG clipboard item, or explains when the browser cannot',async()=>{
 const png=new Blob(['png'],{type:'image/png'});
 vi.stubGlobal('fetch',vi.fn(async()=>({ok:true,blob:async()=>png})));
 const items:any[]=[];
 class FakeClipboardItem{data:Record<string,Promise<Blob>|Blob>;constructor(data:Record<string,Promise<Blob>|Blob>){this.data=data;items.push(this);}}
 const write=vi.fn(async(list:FakeClipboardItem[])=>{await Promise.all(list.map(item=>item.data['image/png']));});
 define(navigator,'clipboard',{value:{write,writeText:vi.fn()}});
 vi.stubGlobal('ClipboardItem',FakeClipboardItem);
 await renderViewer(1);
 await click(button('复制图片'));
 await act(async()=>{await Promise.resolve();});
 expect(write).toHaveBeenCalledTimes(1);
 expect(Object.keys(items[0].data)).toEqual(['image/png']);
 expect(await items[0].data['image/png']).toBe(png);
 expect($('.doc-viewer-feedback')?.textContent).toBe('已复制图片');
 vi.stubGlobal('ClipboardItem',undefined);
 await click(button('复制图片'));
 expect($('.doc-viewer-feedback')?.textContent).toBe('当前浏览器不支持复制图片，请改用下载。');
 vi.stubGlobal('ClipboardItem',FakeClipboardItem);
 write.mockRejectedValueOnce(new DOMException('denied','NotAllowedError'));
 await click(button('复制图片'));
 await act(async()=>{await Promise.resolve();});
 expect($('.doc-viewer-feedback')?.textContent).toBe('复制图片失败，浏览器可能拒绝了剪贴板访问，请改用下载。');
});

test('English labels come from the translation table',async()=>{
 setLanguage('en',false);
 await renderViewer(2);
 expect($('.doc-viewer-label')?.textContent).toBe('Image 3');
 expect(document.querySelector('.doc-viewer-segmented')?.textContent).toBe('WhiteGrayDark');
 for(const label of ['Previous image','Next image','Zoom in','Zoom out','Fit to screen','Actual size 1:1','Rotate 90° clockwise','Copy image','Close'])button(label);
});

test('the document reader collects loaded figures, captions and labels and opens the viewer at the clicked one',async()=>{
 define(HTMLImageElement.prototype,'complete',{get(){return true;}});
 define(HTMLImageElement.prototype,'naturalWidth',{get(){return Number((this as HTMLImageElement).dataset.w||0);}});
 define(HTMLImageElement.prototype,'naturalHeight',{get(){return Number((this as HTMLImageElement).dataset.h||0);}});
 const body=`<figure><img src="/api/assets/1.png" data-w="800" data-h="400" alt="img"><figcaption><b>Fig. 1.</b> Block diagram.<button type="button">查看公式源码</button></figcaption></figure>
  <p>Body text.</p><img src="/api/assets/broken.png" data-failed="1" data-w="10" data-h="10"><img src="/api/assets/pending.png" data-w="0">
  <figure class="ltx_figure"><div class="ltx_flex_figure"><figure class="ltx_subfigure"><img src="/api/assets/2.png" data-w="600" data-h="300" alt=""><figcaption>(a) Transient</figcaption></figure></div><figcaption>Figure 2: Simulation results.</figcaption></figure>
  <p><img src="/api/assets/3.png" data-w="500" data-h="500" alt="Chip micrograph"></p>`;
 vi.stubGlobal('fetch',vi.fn(async(path:string)=>{if(path==='/api/content/7/body')return new Response(body);throw Error('Unexpected request '+path);}));
 const fetcher=vi.fn(async()=>({state:'ready',document:{version:'v1',body_url:'/api/content/7/body',source:'arxiv_html',toc:[],assets_ready:3,assets_total:3,fetched_at:null}}));
 const paperMeta:DocumentImagePaperMeta={source:'arxiv',year:'2024-03-01',id:'2403.01234v2',title:'Low-Power SAR ADC for Edge AI'};
 await act(async()=>root.render(<DocumentReader resource={{href:'/api/content/7'}} fetcher={fetcher} automatic={false} paperSource="arxiv" paperMeta={paperMeta}/>));
 await act(async()=>{await new Promise(resolve=>setTimeout(resolve,0));});
 const target=host.querySelector<HTMLImageElement>('img[src="/api/assets/2.png"]')!;
 expect(target).not.toBeNull();
 await click(target);
 expect($('.doc-viewer-count')?.textContent).toBe('2 / 3');
 expect($('.doc-viewer-label')?.textContent).toBe('Fig. 2a');
 expect($('.doc-viewer-heading')?.getAttribute('title')).toBe('2024_arXiv2403.01234v2_LowPower_SAR_ADC_Fig2a.png');
 expect($('.doc-viewer-caption-text')?.textContent).toBe('Figure 2: Simulation results.\n(a) Transient');
 await key('ArrowLeft');
 expect($('.doc-viewer-label')?.textContent).toBe('Fig. 1');
 expect($('.doc-viewer-caption-text')?.textContent).toBe('Fig. 1. Block diagram.');
 await key('ArrowRight');await key('ArrowRight');
 expect($('.doc-viewer-label')?.textContent).toBe('图片 3');
 expect($('.doc-viewer-caption-text')?.textContent).toBe('Chip micrograph');
 expect($('.doc-viewer-heading')?.getAttribute('title')).toBe('2024_arXiv2403.01234v2_LowPower_SAR_ADC_img03.png');
 await key('Escape');
 expect($('dialog.doc-viewer')).toBeNull();
 expect(document.activeElement).toBe(target);
 // Failed and unloaded images never open the viewer.
 await click(host.querySelector('img[src="/api/assets/broken.png"]')!);
 await click(host.querySelector('img[src^="/api/assets/pending.png"]')!);
 expect($('dialog.doc-viewer')).toBeNull();
});
