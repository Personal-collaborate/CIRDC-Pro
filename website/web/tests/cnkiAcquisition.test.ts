import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
Object.assign(globalThis,{document:{documentElement:{lang:''}},window:{addEventListener(){}}});
const {setLanguage,t}=await import('../src/i18n.ts');
setLanguage('en',false);

const source = (name:string) => readFileSync(new URL('../src/' + name, import.meta.url), 'utf8');

test('CNKI body search and the detail page agree on the physical PDF page fragment', () => {
 const reader = source('ReaderPage.tsx'), detail = source('CnkiPage.tsx');
 assert.match(reader, /!paper\.resources\?\.reading_ready&&cnkiPdfReady\(paper\)/);
 assert.match(reader, /'#pdf-reader&page='\+pdfPage/);
 assert.match(detail, /'\/files\/pdf#page='\+pdfPage/);
 assert.equal(t('在 PDF 第 {page} 页定位', {page: '18'}), 'Locate on PDF page 18');
 assert.equal(t('打开 PDF 第 {page} 页', {page: '18'}), 'Open PDF at page 18');
});

test('CNKI details submit only on demand and refresh references when the PDF arrives', () => {
 const detail = source('CnkiPage.tsx');
 assert.equal(detail.match(/'\/resources\/ensure','POST'/g)?.length, 1);
 assert.match(detail, /retry:acquisitionState==='failed'/);
 assert.match(detail, /visibilitychange/);
 assert.match(detail, /'\/api\/cnki\/requests\/'/);
 assert.match(detail, /base\+'\/resources'/);
 assert.match(detail, /<PaperReferences key=\{base\+':'\+pdfReady\}/);
 for (const message of ['全文等待获取', '正在获取全文', '全文已接收，等待转换', '正在转换全文',
  '知网验证挂起，请联系管理员', '文件受 DRM 保护，无法转换', '全文暂不可获取', '全文获取失败', '全文按需获取尚未配置']) {
  assert.match(detail, new RegExp(message));
  assert.notEqual(t(message), message);
 }
});

test('CNKI admin queue exposes manual and batch actions through the CSRF-protected endpoint', () => {
 const admin = source('CnkiAdminDesk.tsx');
 assert.match(admin, /fetch\(base \+ '\/fulltext\/ensure'/);
 assert.match(admin, /'X-CSRF-Token': csrf/);
 assert.match(admin, /paper_ids: ids\.map\(Number\)/);
 assert.match(admin, /input type="checkbox"/);
 for (const message of ['全文按需队列', '触发获取', '批量重试', '全文 P0', '题录 P1']) {
  assert.match(admin, new RegExp(message));
  assert.notEqual(t(message), message);
 }
});
