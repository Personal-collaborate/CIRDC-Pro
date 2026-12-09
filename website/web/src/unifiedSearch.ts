import {cnkiTaxonomyKeys, type CnkiTaxonomyFilters} from './cnkiTaxonomy.ts';
import type {SearchOptions} from './searchOptions';
export type Source='ieee'|'arxiv'|'cnki';
export const allSources:Source[]=['ieee','arxiv','cnki'];
export function configuredSources():Source[]{return typeof document!=='undefined'&&document.querySelector('meta[name="cirdc-cnki"][content="enabled"]')?[...allSources]:['ieee','arxiv'];}
const identifierKinds=['doi','number','arxiv_id','cnki_id'] as const;
const identifierReasons=['source_unselected','field_bypassed','filters_bypassed','ieee_doi_number_fallback'] as const;
export type IdentifierFallback={
 kind:typeof identifierKinds[number];
 normalized:string;
 reasons:Array<typeof identifierReasons[number]>;
 bypassed_filters:string[];
 bypassed_field:string|null;
 matched_sources:Source[];
 unselected_sources:Source[];
 match_reason?:'ieee_doi_number_fallback'|null;
};

export function parseIdentifierFallback(value:unknown):IdentifierFallback|undefined{
 if(value===undefined)return undefined;
 if(!value||typeof value!=='object')throw Error('invalid_identifier_fallback');
 const fallback=value as Partial<IdentifierFallback>;
 if(!fallback.kind||!identifierKinds.includes(fallback.kind)
  ||typeof fallback.normalized!=='string'||!fallback.normalized
  ||!Array.isArray(fallback.reasons)||!fallback.reasons.every(reason=>identifierReasons.includes(reason))
  ||!Array.isArray(fallback.bypassed_filters)||!fallback.bypassed_filters.every(key=>typeof key==='string')
  ||(fallback.bypassed_field!==null&&typeof fallback.bypassed_field!=='string')
  ||!Array.isArray(fallback.matched_sources)||!fallback.matched_sources.every(source=>allSources.includes(source))
  ||!Array.isArray(fallback.unselected_sources)||!fallback.unselected_sources.every(source=>allSources.includes(source))
  ||(fallback.match_reason!=null&&fallback.match_reason!=='ieee_doi_number_fallback')){
  throw Error('invalid_identifier_fallback');
 }
 return fallback as IdentifierFallback;
}

export function identifierFallbackMessages(
 fallback:IdentifierFallback,
 t:(key:string,values?:Record<string,string>)=>string,
 sourceLabel:(source:Source)=>string,
 fieldLabel:(field:string)=>string,
){
 const messages:string[]=[];
 if(fallback.unselected_sources.length){
  messages.push(t('已直达未勾选来源 {sources} 的论文。',{sources:fallback.unselected_sources.map(sourceLabel).join(' / ')}));
 }
 if(fallback.bypassed_filters.length)messages.push(t('本次检索已临时忽略筛选条件，左侧配置已保留。'));
 if(fallback.bypassed_field){
  messages.push(t('已忽略字段限制（{field}），按精确标识查找。',{field:fieldLabel(fallback.bypassed_field)}));
 }
 if(fallback.match_reason==='ieee_doi_number_fallback'||fallback.reasons.includes('ieee_doi_number_fallback')){
  messages.push(t('该 IEEE 论文库内 DOI 暂缺，已按文章号兜底匹配。'));
 }
 return messages;
}

/** Every key of the home page query. IEEE and arXiv filters stay in state while their source is unchecked. */
export type UnifiedFilters=SearchOptions&CnkiTaxonomyFilters&{sources:string;limit:string;year_from:string;year_to:string;
 venue_tags:string;kind:string;venue:string;abstract_state:string;keywords_state:string;author_source:string;author_id:string;author_unidentified:string;
 category:string;degree:string;institution:string;advisor:string;major:string;clc:string;has_fulltext:string;cnki_flag:string;fund_filter:string;special_topic:string};
const common=['sources','q','field','sort','view','k','terms','limit','year_from','year_to'] as const;
export const ieeeKeys=['venue_tags','kind','venue','abstract_state','keywords_state','author_source','author_id','author_unidentified'] as const;
export const arxivKeys=['category'] as const;
export const cnkiKeys=['degree','institution','advisor','major','clc','has_fulltext','cnki_flag','fund_filter','special_topic',...cnkiTaxonomyKeys] as const;
export const fieldSources:Record<string,Source[]>={all:allSources,title:allSources,authors:allSources,abstract:allSources,keywords:['ieee','cnki'],body:['ieee','cnki'],categories:['arxiv'],advisor:['cnki'],institution:['cnki'],major:['cnki'],clc:['cnki']};
const fieldOrder=['all','title','authors','keywords','abstract','body','categories','advisor','institution','major','clc'];

export function blankFilters(limit:string,available:Source[]=configuredSources()):UnifiedFilters{
 return {sources:available.join(','),q:'',field:'all',sort:'',view:'',k:'',terms:'',limit,year_from:'',year_to:'',venue_tags:'',kind:'',venue:'',abstract_state:'',keywords_state:'',author_source:'',author_id:'',author_unidentified:'',category:'',degree:'',institution:'',advisor:'',major:'',clc:'',has_fulltext:'',cnki_flag:'',fund_filter:'',special_topic:'',inst_tiers:'',inst_any:'',ic_tracks:''};
}
/** Checked sources in a stable order; an empty or unknown value means both. */
export function selectedSources(value:string):Source[]{
 const wanted=new Set(value.split(',').map(part=>part.trim().toLowerCase()));
 const chosen=allSources.filter(source=>wanted.has(source));
 return chosen.length?chosen:configuredSources();
}
/** At least one source stays checked. */
export function toggleSource(value:string,source:Source,checked:boolean){
 const current=new Set(selectedSources(value));
 if(checked)current.add(source);else if(current.size>1)current.delete(source);
 return allSources.filter(item=>current.has(item)).join(',');
}

export function clearIdentifierFallbackFilters(f:UnifiedFilters,fallback:IdentifierFallback):UnifiedFilters{
 const sources=fallback.unselected_sources.length
  ?fallback.matched_sources.reduce((selected,source)=>toggleSource(selected,source,true),f.sources)
  :f.sources;
 const sort=sources!=='cnki'&&(f.sort==='cited'||f.sort==='downloads')?'':f.sort;
 return {...blankFilters(f.limit),sources,q:f.q,sort,view:f.view,k:f.k,terms:f.terms};
}
/** Search fields offered for the checked sources. */
export function fieldsFor(sources:Source[]){
 return fieldOrder.filter(field=>fieldSources[field].some(source=>sources.includes(source)));
}
/** The source a field is limited to, when another checked source cannot match it. */
export function fieldOnlySource(field:string,sources:Source[]):Source|null{
 const supported=(fieldSources[field]||allSources).filter(source=>sources.includes(source));
 return supported.length===1&&sources.length>1?supported[0]:null;
}
/** With a query, results rank by relevance unless the reader picked dates; without one, newest first. */
export function effectiveSort(f:Pick<UnifiedFilters,'q'|'sort'>){return f.sort||(f.q.trim()?'relevance':'year');}

/** Read the home page URL; the retired `source=arxiv` mode opens with only arXiv checked. */
export function filtersFromSearch(search:string,limit:string,available:Source[]=configuredSources()):UnifiedFilters{
 const params=new URLSearchParams(search),f=blankFilters(limit,available);
 for(const key of Object.keys(f) as (keyof UnifiedFilters)[])if(params.has(key))f[key]=params.get(key)||'';
 if(!params.has('sources')&&allSources.includes(params.get('source') as Source))f.sources=params.get('source')!;
 f.sources=(selectedSources(f.sources).filter(source=>available.includes(source)).join(',')||available.join(','));
 if(!fieldsFor(selectedSources(f.sources)).includes(f.field))f.field='all';
 if(f.sources!=='cnki'&&(f.sort==='cited'||f.sort==='downloads'))f.sort='';
 return f;
}
/** Only conditions of checked sources appear in the URL and the request. */
export function activeEntries(f:UnifiedFilters){
 const sources=selectedSources(f.sources);
 const keys=[...common,...(sources.includes('ieee')?ieeeKeys:[]),...(sources.includes('arxiv')?arxivKeys:[]),...(sources.includes('cnki')?cnkiKeys:[])];
 return keys.filter(key=>!!f[key]).map(key=>[key,f[key]] as [string,string]);
}
export function searchHref(f:UnifiedFilters){return '/?'+new URLSearchParams(activeEntries(f));}
/** Request parameters; IEEE family tags become publication numbers as on the former IEEE page. */
export function requestParams(f:UnifiedFilters,venueNumbers:(tags:string)=>string[]){
 const params=new URLSearchParams(activeEntries(f).filter(([key])=>key!=='venue_tags'));
 params.set('sort',effectiveSort(f));
 if(selectedSources(f.sources).includes('ieee')){const ids=venueNumbers(f.venue_tags);if(ids.length)params.set('venue_any',ids.join(','));}
 return params;
}

/** Rows of both sources share one selection; the key names the source so equal numeric ids never collide. */
export function paperKey(source:Source,id:string|number){return source+':'+id;}
export function parsePaperKey(key:string):{source?:Source;id:string}{
 const match=/^(ieee|arxiv|cnki):(.+)$/.exec(key);
 return match?{source:match[1] as Source,id:match[2]}:{id:key};
}

export type SourceStatus={enabled?:boolean;selected?:boolean;status:string;total:number|null;total_exact?:boolean;error?:string};
export type SourceNote={source:Source;code:string;field?:string};
/** Sources a reader checked that did not answer; a skipped field or unconfigured source is reported separately. */
export function unavailableSources(sources:Partial<Record<Source,SourceStatus>>|undefined){
 return allSources.filter(source=>sources?.[source]?.status==='error');
}
