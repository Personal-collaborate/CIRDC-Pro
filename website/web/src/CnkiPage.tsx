import {lazy,Suspense,useCallback,useEffect,useRef,useState} from 'react';
import {api} from './api';
import {cnkiCitationRecord,cnkiAdvisorHref,cnkiDocumentResponse,type CnkiThesis} from './cnkiCitations';
import {t,useLanguage} from './i18n';
import ScientificTitle from './ScientificTitle';
import AbstractText from './AbstractText';
import ReaderLayoutControls,{useReaderLayout} from './ReaderLayoutControls';
import SelectionCopy from './SelectionCopy';
import Icon from './Icon';
import PaperSearchBar from './PaperSearchBar';
import BackToTop from './BackToTop';
import {PaperPdfLink,PaperSourceLink} from './PaperResourceLinks';
import FavoriteButton from './FavoriteButton';
import {useFavoriteStates} from './favorites';
import {useAccount} from './account';
import PaperReferences from './PaperReferences';
import type {ReferenceJump} from './paperReferenceData';
import './cnki.css';

const DocumentReader=lazy(()=>import('./DocumentReader').then(m=>({default:m.DocumentReader})));
const documentFetcher=async(path:string)=>cnkiDocumentResponse(await api(path));

const CitationDialog=lazy(()=>import('./CitationDialog'));

type DetailThesis=CnkiThesis&{
 title_en?:string|null;
 clc_codes?:string[];
 keywords?:string[];
 keywords_en?:string[];
 abstract?:string;
 abstract_en?:string|null;
 fund?:string|null;
 pages?:string|null;
 db_code?:string;
 filename?:string|null;
 source_database?:string;
 metadata_source?:string;
 resources?:{resources?:{pdf?:{state:string};document?:{state:string}}};
};

function degreeLabel(degree?:string){
 if(degree==='doctoral')return t('博士论文');
 if(degree==='master')return t('硕士论文');
 return t('学位论文');
}

function safeCnkiHref(url?:string|null){
 if(!url)return '';
 return /^https:\/\/[a-z0-9.-]*cnki\.(?:net|com\.cn)\//i.test(url)?url:'';
}

export default function CnkiPage(){
 return <CnkiDetail/>;
}

function advisorsFor(paper:DetailThesis|null){
 return (paper?.advisors||[]).filter(Boolean).map((name,index)=><span key={name}>{index>0?'、':''}<a href={cnkiAdvisorHref(paper?.institution||'',name)}>{name}</a></span>);
}

function CnkiDetail(){
 useLanguage();
 const params=new URLSearchParams(location.search),initialQuery=params.get('q')||'';
 const paperId=location.pathname.match(/^\/cnki\/papers\/(\d+)$/)?.[1];
 useFavoriteStates(paperId?[{source:'cnki',paperId}]:[],!!useAccount().user);
 const [paper,setPaper]=useState<DetailThesis|null>(null);
 const [referenceJump,setReferenceJump]=useState<ReferenceJump|null>(null);
 const handleReferenceJump=useCallback((order:number,source:HTMLElement)=>setReferenceJump(previous=>({order,source,token:(previous?.token||0)+1})),[]);
 const [citationOpen,setCitationOpen]=useState(false);
 const [error,setError]=useState('');
 const [abstractExpanded,setAbstractExpanded]=useState(true);
 const [abstractEnExpanded,setAbstractEnExpanded]=useState(true);
 const pageTop=useRef<HTMLHeadingElement>(null);
 const readerRef=useRef<HTMLDivElement>(null);
 const documentReady=paper?.resources?.resources?.document?.state==='ready';
 const scrollToReader=useCallback(()=>{
  if(location.hash==='#reader')readerRef.current?.scrollIntoView({block:'start'});
 },[]);
 useEffect(()=>{if(documentReady)scrollToReader();},[documentReady,scrollToReader]);
 const {layout,update,reset}=useReaderLayout();

 useEffect(()=>{
  let active=true;
  setError('');
  void api('/api/cnki/papers/'+paperId)
   .then(v=>{if(active)setPaper(v.paper);})
   .catch(e=>{if(active)setError((e as Error).message);});
  return()=>{active=false;};
 },[paperId]);

 const citationFetcher=useCallback(async(path:string)=>{
  if(!paper||path!=='/api/papers/'+paper.paper_id)throw Error('invalid_cnki_paper_request');
  return {paper:{number:String(paper.paper_id),record:cnkiCitationRecord(paper)}};
 },[paper]);

 const base='/api/cnki/papers/'+paperId;
 const advisorLinks=advisorsFor(paper);
 const informationId='cnki-information-'+paperId;
 const externalHref=safeCnkiHref(paper?.cnki_url);
 const advisors=(paper?.advisors||[]).filter(Boolean);
 const keywords=[...(paper?.keywords||[]),...(paper?.keywords_en||[])].filter((v,i,a)=>v&&a.indexOf(v)===i);

 return <><main id="main" className="workspace detail-page cnki-page" data-copy-scope style={{'--reader-page-width':layout.pageWidth+'px','--reader-toc-width':layout.tocWidth+'px','--reader-font-scale':layout.fontScale/100,'--publication-column-width':(layout.infoOpen?layout.infoWidth:44)+'px'} as React.CSSProperties}>
  {error&&<p role="alert" className="error">{t(error)}</p>}
  {!paper&&!error?<p role="status">{t('正在读取论文…')}</p>:paper&&<>
   <div className="detail-toolbar">
    <button type="button" className="back" onClick={()=>{const back=new URLSearchParams(params);if(!back.has('sources'))back.set('sources','cnki');back.delete('source');back.set('restore','1');location.href='/?'+back;}}><Icon name="back"/>{t('返回检索')}</button>
    <PaperSearchBar number={paper.cnki_id} initialQuery={initialQuery} onSearch={q=>{location.href='/?'+new URLSearchParams({source:'cnki',q});}}/>
    <ReaderLayoutControls layout={layout} onChange={update} onReset={reset}/>
   </div>
   <header className="detail-header">
    <p className="detail-kicker" data-copy-ignore>
     <span className={'cnki-degree-badge'+(paper.degree==='doctoral'?' is-doctoral':'')}>{degreeLabel(paper.degree)}</span>
     {paper.institution&&<> · {paper.institution}</>}
     {paper.degree_year&&<> · {paper.degree_year}</>}
     {paper.cnki_id&&<> · {paper.cnki_id}</>}
    </p>
    <h1 ref={pageTop} tabIndex={-1} data-copy-content="title"><ScientificTitle value={paper.title}/></h1>
    {paper.title_en&&<p className="cnki-title-en">{paper.title_en}</p>}
    <p className="authors cnki-detail-authors" data-copy-content="authors">
     {paper.author||t('未知作者')}
     {advisors.length>0&&<span className="muted"> · {t('导师')}：{advisorLinks}</span>}
    </p>
    <div className="detail-record-toolbar"><div className="detail-record-actions">
     <button type="button" className="detail-citation-trigger" aria-label={t('获取引用格式：')+paper.title} onClick={()=>setCitationOpen(true)}><Icon name="quote"/>{t('引用')}</button>
     <FavoriteButton target={{source:'cnki',paperId:String(paper.paper_id)}} title={paper.title} detail/>
     {paper.resources?.resources?.pdf?.state==='ready'&&<PaperPdfLink href={base+'/pdf/reader'}/>}
     {externalHref&&<PaperSourceLink href={externalHref} label={t('知网原文页')}/>}
    </div></div>
   </header>
   <div className="detail-grid">
    <section className="detail-main" aria-label={t('论文内容')}>
     <section className="panel abstract-panel">
      <div className="section-heading references-heading">
       <h2><button type="button" className="reference-toggle" aria-label={abstractExpanded?t('收起摘要'):t('展开摘要')} aria-controls="cnki-abstract" aria-expanded={abstractExpanded} onClick={()=>setAbstractExpanded(v=>!v)}>{t('摘要')}</button></h2>
      </div>
      <div id="cnki-abstract" hidden={!abstractExpanded}>
       <p className="abstract" data-copy-content="abstract"><AbstractText value={paper.abstract||t('暂无摘要')}/></p>
       {paper.abstract_state==='preview'&&<p className="cnki-abstract-preview" data-copy-ignore>{t('当前为题录预览摘要，导入全文后自动补全完整摘要')}</p>}
       {keywords.length>0&&<div className="cnki-keywords" aria-label={t('关键词')}>{keywords.map(kw=><a key={kw} className="cnki-keyword-chip" href={'/?'+new URLSearchParams({source:'cnki',q:kw})}>{kw}</a>)}</div>}
      </div>
     </section>
     {paper.abstract_en&&<section className="panel abstract-panel">
      <div className="section-heading references-heading">
       <h2><button type="button" className="reference-toggle" aria-label={abstractEnExpanded?t('收起英文摘要'):t('展开英文摘要')} aria-controls="cnki-abstract-en" aria-expanded={abstractEnExpanded} onClick={()=>setAbstractEnExpanded(v=>!v)}>{t('英文摘要')}</button></h2>
      </div>
      <div id="cnki-abstract-en" hidden={!abstractEnExpanded}>
       <p className="abstract"><AbstractText value={paper.abstract_en}/></p>
      </div>
     </section>}
     {documentReady&&<div id="reader" ref={readerRef}><Suspense fallback={<p role="status">{t('正在加载正文…')}</p>}><DocumentReader resource={{href:base+'/document'}} fetcher={documentFetcher} paperNumber={String(paper.paper_id)} onReady={scrollToReader} onReference={handleReferenceJump} automatic={false}/></Suspense></div>}
     <PaperReferences number={String(paper.paper_id)} fetcher={api} basePath={base+'/references'} jump={referenceJump}/>
    </section>
    <aside className={'publication-sidebar'+(!layout.infoOpen?' is-collapsed':'')}>
     {!layout.infoOpen&&<button type="button" className="publication-sidebar-rail" aria-label={t('展开学位信息')} aria-expanded={false} aria-controls={informationId} onClick={()=>update({infoOpen:true})}><Icon name="right"/><span className="publication-sidebar-rail-label">{t('学位信息')}</span></button>}
     <div id={informationId} className="panel bibliographic" hidden={!layout.infoOpen}>
      <div className="publication-sidebar-heading">
       <h2>{t('学位信息')}</h2>
       <button type="button" className="publication-sidebar-toggle" aria-label={t('收起学位信息')} aria-expanded={true} aria-controls={informationId} onClick={()=>update({infoOpen:false})}><Icon name="right"/></button>
      </div>
      <dl>
       {[
        [t('知网编号'),paper.cnki_id],
        [t('学位级别'),degreeLabel(paper.degree)],
        [t('学位授予单位'),paper.institution],
        [t('导师'),advisorLinks],
        [t('学科专业'),paper.major],
        [t('授予年份'),paper.degree_year?String(paper.degree_year):''],
        [t('中图分类号'),(paper.clc_codes||[]).join('; ')],
        ['DOI',paper.doi],
        [t('基金资助'),paper.fund],
        [t('页数'),paper.pages],
        [t('来源库'),paper.db_code||paper.source_database],
       ].map(([label,value])=><div className="bibliographic-row" key={label as string}><dt>{label}</dt><dd>{value||'—'}</dd></div>)}
      </dl>
     </div>
    </aside>
   </div>
   <BackToTop target={pageTop}/>
  </>}
 </main><SelectionCopy/>{citationOpen&&paper&&<Suspense fallback={<p className="hint" role="status">{t('正在生成引用…')}</p>}><CitationDialog numbers={[String(paper.paper_id)]} fetcher={citationFetcher} filenamePrefix="cnki" onClose={()=>setCitationOpen(false)}/></Suspense>}</>;
}
