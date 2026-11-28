import {test} from 'node:test';
import assert from 'node:assert/strict';
import {blankFilters,effectiveSort,fieldOnlySource,fieldsFor,filtersFromSearch,paperKey,parsePaperKey,requestParams,searchHref,selectedSources,toggleSource,unavailableSources} from '../src/unifiedSearch.ts';

test('both sources are checked by default and one always stays checked',()=>{
 assert.deepEqual(selectedSources(''),['ieee','arxiv']);
 assert.deepEqual(selectedSources('arxiv,ieee'),['ieee','arxiv']);
 assert.deepEqual(selectedSources('bogus'),['ieee','arxiv']);
 assert.equal(toggleSource('ieee,arxiv','ieee',false),'arxiv');
 assert.equal(toggleSource('arxiv','arxiv',false),'arxiv');
 assert.equal(toggleSource('arxiv','ieee',true),'ieee,arxiv');
});

test('fields follow the checked sources and single-source fields are named',()=>{
 assert.deepEqual(fieldsFor(['ieee','arxiv']),['all','title','authors','keywords','abstract','body','categories']);
 assert.deepEqual(fieldsFor(['ieee']),['all','title','authors','keywords','abstract','body']);
 assert.deepEqual(fieldsFor(['arxiv']),['all','title','authors','abstract','categories']);
 assert.equal(fieldOnlySource('keywords',['ieee','arxiv']),'ieee');
 assert.equal(fieldOnlySource('categories',['ieee','arxiv']),'arxiv');
 assert.equal(fieldOnlySource('keywords',['ieee']),null);
 assert.equal(fieldOnlySource('title',['ieee','arxiv']),null);
});

test('the URL keeps only conditions of checked sources and maps the retired arXiv mode',()=>{
 const legacy=filtersFromSearch('?source=arxiv&q=adc&field=keywords','25');
 assert.equal(legacy.sources,'arxiv');assert.equal(legacy.field,'all');assert.equal(legacy.q,'adc');
 const f={...blankFilters('25'),sources:'arxiv',q:'adc',category:'eess.SP',venue_tags:'jssc',kind:'Journals',year_from:'2024'};
 assert.equal(searchHref(f),'/?sources=arxiv&q=adc&field=all&limit=25&year_from=2024&category=eess.SP');
 const both=requestParams({...f,sources:'ieee,arxiv'},tags=>tags?['4','81']:[]);
 assert.equal(both.get('venue_any'),'4,81');assert.equal(both.get('kind'),'Journals');assert.equal(both.get('category'),'eess.SP');assert.equal(both.has('venue_tags'),false);
 assert.equal(requestParams({...f,sources:'ieee'},()=>['4']).has('category'),false);
});

test('without a query the order is newest first unless chosen',()=>{
 assert.equal(effectiveSort({q:'',sort:''}),'year');
 assert.equal(effectiveSort({q:'adc',sort:''}),'relevance');
 assert.equal(effectiveSort({q:'adc',sort:'year'}),'year');
});

test('row keys keep equal numeric ids from different sources apart',()=>{
 assert.notEqual(paperKey('ieee','12'),paperKey('arxiv','12'));
 assert.deepEqual(parsePaperKey(paperKey('arxiv','12')),{source:'arxiv',id:'12'});
 assert.deepEqual(parsePaperKey('10234567'),{id:'10234567'});
 assert.deepEqual(unavailableSources({ieee:{status:'ok',total:3},arxiv:{status:'error',total:null}}),['arxiv']);
 assert.deepEqual(unavailableSources({ieee:{status:'ok',total:3},arxiv:{status:'skipped_field',total:null}}),[]);
});

test('configured CNKI joins defaults, legacy links and source-specific filters',()=>{
 const available=['ieee','arxiv','cnki'] as const;
 const initial=blankFilters('25',[...available]);
 assert.equal(initial.sources,'ieee,arxiv,cnki');
 const legacy=filtersFromSearch('?source=cnki&advisor=王老师&institution=示例大学','25',[...available]);
 assert.equal(legacy.sources,'cnki');
 assert.deepEqual(fieldsFor(['cnki']),['all','title','authors','keywords','abstract','body','advisor','institution','major','clc']);
 const params=requestParams({...legacy,has_fulltext:'1',degree:'doctoral',category:'cs.AR',venue:'4'},()=>[]);
 assert.equal(params.get('advisor'),'王老师');assert.equal(params.get('has_fulltext'),'1');
 assert.equal(params.has('category'),false);assert.equal(params.has('venue'),false);
 const hidden=filtersFromSearch('?sources=cnki&degree=doctoral','25',['ieee','arxiv']);
 assert.equal(hidden.sources,'ieee,arxiv');assert.equal(requestParams(hidden,()=>[]).has('degree'),false);
 assert.deepEqual(parsePaperKey('cnki:12'),{source:'cnki',id:'12'});
 assert.notEqual(paperKey('cnki',12),paperKey('ieee',12));
 assert.equal(fieldOnlySource('keywords',['ieee','arxiv','cnki']),null);
 assert.equal(fieldOnlySource('body',['ieee','arxiv','cnki']),null);
 assert.equal(fieldOnlySource('body',['arxiv','cnki']),'cnki');
});

test('CNKI native filters travel together and metric sorts require a single CNKI source in the UI',()=>{
 const sources= ['ieee','arxiv','cnki'] as const;
 const url='?sources=cnki&sort=cited&cnki_flag=excellent,hot&fund_filter=nsfc&special_topic=微电子学';
 const filters=filtersFromSearch(url,'25',[...sources]);
 const params=requestParams(filters,()=>[]);
 assert.equal(params.get('sort'),'cited');
 assert.equal(params.get('cnki_flag'),'excellent,hot');
 assert.equal(params.get('fund_filter'),'nsfc');
 assert.equal(params.get('special_topic'),'微电子学');
 const mixed=filtersFromSearch(url.replace('sources=cnki','sources=ieee,cnki'),'25',[...sources]);
 assert.equal(mixed.sort,'');
 assert.equal(requestParams(mixed,()=>[]).get('sort'),'year');
 const ieee=requestParams({...filters,sources:'ieee',sort:''},()=>[]);
 for(const key of ['cnki_flag','fund_filter','special_topic'])assert.equal(ieee.has(key),false);
});

test('CNKI taxonomy survives link restoration and stays scoped to checked CNKI',()=>{
 const available=['ieee','arxiv','cnki'] as const;
 const filters=filtersFromSearch('?sources=cnki&inst_tiers=me_9%2Cproj_985&inst_any=gqhau%2C东南大学&ic_tracks=rf_mmwave','25',[...available]);
 const params=requestParams(filters,()=>[]);
 assert.equal(params.get('inst_tiers'),'me_9,proj_985');
 assert.equal(params.get('inst_any'),'gqhau,东南大学');
 assert.equal(params.get('ic_tracks'),'rf_mmwave');
 assert.deepEqual(filtersFromSearch(searchHref(filters).slice(1),'25',[...available]),filters);
 const hidden=requestParams({...filters,sources:'ieee,arxiv'},()=>[]);
 for(const key of ['inst_tiers','inst_any','ic_tracks'])assert.equal(hidden.has(key),false);
});
