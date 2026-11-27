import {useEffect,useId,useState} from 'react';
import {api} from './api';
import {t} from './i18n';
import {cnkiAdvisorParameters} from './cnkiCitations';
import type {UnifiedFilters} from './unifiedSearch';

type Advisor={institution:string;advisor:string;total:number;doctoral:number;master:number;year_from:number|null;year_to:number|null;top_keywords:{name:string}[];top_majors:{name:string}[]};
/** CNKI conditions share the unified page's apply/reset and URL state. Lineage reads only stored metadata. */
export default function CnkiFilters({filters,applied,formId,onChange,onAdvisor}:{filters:UnifiedFilters;applied:UnifiedFilters;formId:string;onChange:(key:keyof UnifiedFilters,value:string)=>void;onAdvisor:(institution:string,advisor:string)=>void}){
 const id=useId(),[open,setOpen]=useState(false),[items,setItems]=useState<Advisor[]>([]),[busy,setBusy]=useState(false),[error,setError]=useState(''),[retry,setRetry]=useState(0);
 const [overview,setOverview]=useState<{institutions:{name:string}[];majors:{name:string}[]}>();
 useEffect(()=>{const controller=new AbortController();void api('/api/cnki/overview','GET',undefined,controller.signal).then(setOverview).catch(()=>{});return()=>controller.abort();},[]);
 useEffect(()=>{
  if(!open)return;const controller=new AbortController();let active=true;setBusy(true);setError('');setItems([]);
  void api('/api/cnki/advisors?'+cnkiAdvisorParameters(applied),'GET',undefined,controller.signal)
   .then(value=>{if(active)setItems(value.items);}).catch(reason=>{if(active&&!controller.signal.aborted)setError((reason as Error).message);})
   .finally(()=>{if(active)setBusy(false);});
  return()=>{active=false;controller.abort();};
 },[open,applied.institution,applied.advisor,applied.degree,retry]);
 return <section className="filter-source-group cnki-filters" aria-label={t('知网硕博')}>
  <h2 className="filter-source-heading">{t('知网硕博')}</h2>
  <label>{t('学位级别')}<select form={formId} name="degree" value={filters.degree} onChange={e=>onChange('degree',e.target.value)}><option value="">{t('全部')}</option><option value="doctoral">{t('博士')}</option><option value="master">{t('硕士')}</option></select></label>
  {(['institution','advisor','major','clc'] as const).map(key=><label key={key}>{t({institution:'学位授予单位',advisor:'导师',major:'学科专业',clc:'中图分类号'}[key])}<input form={formId} name={key} value={filters[key]} list={key==='institution'||key==='major'?id+'-'+key:undefined} onChange={e=>onChange(key,e.target.value)} maxLength={key==='clc'?32:120}/></label>)}
  <datalist id={id+'-institution'}>{overview?.institutions?.map(item=><option key={item.name} value={item.name}/>)}</datalist>
  <datalist id={id+'-major'}>{overview?.majors?.map(item=><option key={item.name} value={item.name}/>)}</datalist>
  <label className="cnki-fulltext-filter"><input type="checkbox" form={formId} name="has_fulltext" checked={filters.has_fulltext==='1'} onChange={e=>onChange('has_fulltext',e.target.checked?'1':'')}/><span>{t('仅显示全文可用论文')}</span></label>
  <details className="cnki-advisors" open={open} onToggle={event=>setOpen(event.currentTarget.open)}>
   <summary>{t('高校-导师硕博谱系')}</summary>
   {open&&<div className="cnki-advisors-content" aria-busy={busy}>
    {busy&&<p role="status">{t('正在读取导师谱系…')}</p>}
    {error&&<p className="error" role="alert">{t(error)} <button type="button" onClick={()=>setRetry(value=>value+1)}>{t('重试')}</button></p>}
    {!busy&&!error&&(!items.length?<p>{t('当前范围暂无导师谱系记录')}</p>:<ul className="cnki-advisor-list">{items.map(item=><li key={JSON.stringify([item.institution,item.advisor])}>
     <button type="button" className="text-button" onClick={()=>onAdvisor(item.institution,item.advisor)}>{item.institution} · {item.advisor}</button>
     <p>{t('共 {n} 条',{n:item.total})} · {t('博士 / 硕士')} {item.doctoral} / {item.master}</p>
     <p>{[item.year_from,item.year_to].filter(Boolean).join('–')}</p>
     <p>{[...(item.top_majors||[]),...(item.top_keywords||[])].map(value=>value.name).join(' · ')}</p>
    </li>)}</ul>)}
   </div>}
  </details>
 </section>;
}
