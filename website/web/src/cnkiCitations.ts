import type {CitationRecord} from './citations';

export type CnkiThesis = {
  paper_id: string;
  cnki_id: string;
  abstract_state?: 'pending' | 'preview' | 'complete';
  has_document?: boolean;
  has_fulltext?: boolean;
  degree?: 'doctoral' | 'master' | 'unknown';
  title: string;
  author?: string;
  advisors?: string[];
  institution?: string;
  major?: string;
  degree_year?: number | null;
  year?: number | null;
  doi?: string | null;
  cnki_url?: string | null;
};

export function cnkiCitationRecord(thesis: CnkiThesis): CitationRecord {
  const year = thesis.degree_year ?? thesis.year ?? undefined;
  const authors = thesis.author
    ? thesis.author.split(/[;；,，]+/).map(s => s.trim()).filter(Boolean).map(name => ({preferredName: name}))
    : [];
  return {
    source: 'cnki',
    sourceId: thesis.cnki_id,
    articleTitle: thesis.title,
    authors,
    publicationTitle: thesis.institution || '',
    institution: thesis.institution || '',
    advisors: thesis.advisors || [],
    major: thesis.major || '',
    degree: thesis.degree || 'unknown',
    articleContentType: thesis.degree === 'doctoral' ? 'Doctoral Dissertation' : thesis.degree === 'master' ? 'Master Thesis' : 'Dissertation/Thesis',
    publicationYear: year,
    doi: thesis.doi || undefined,
    cnkiUrl: thesis.cnki_url || undefined,
  };
}

export type CnkiSearchFilters={q:string;field:string;sort:string;view:string;k:string;terms:string;limit:string;degree:string;institution:string;advisor:string;has_fulltext:string;major:string;clc:string;year_from:string;year_to:string};
export const cnkiFilterKeys=['q','field','sort','view','k','terms','limit','degree','institution','advisor','has_fulltext','major','clc','year_from','year_to'] as const;
export function cnkiSearchParameters(filters:CnkiSearchFilters){
 return new URLSearchParams(Object.fromEntries(cnkiFilterKeys.filter(key=>!!filters[key]).map(key=>[key,filters[key]])));
}
export function cnkiAdvisorHref(institution:string,advisor:string){
 return '/?'+new URLSearchParams({source:'cnki',institution,advisor});
}
export function cnkiAdvisorParameters(filters:Pick<CnkiSearchFilters,'institution'|'advisor'|'degree'>){
 const p=new URLSearchParams({limit:'30'});
 if(filters.institution)p.set('institution',filters.institution);
 if(filters.advisor)p.set('q',filters.advisor);
 if(filters.degree)p.set('degree',filters.degree);
 return p;
}
// WO-3's native PDF parser uses the shared legacy name; scope its alias to CNKI.
export function cnkiDocumentResponse(value:any){
 return value?.document?.source==='pdf_parse'?{...value,document:{...value.document,source:'cnki_pdf_parse'}}:value;
}
