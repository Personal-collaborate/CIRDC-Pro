"""Unit tests for the independent cirdc.cnki metadata package."""
import json
import sqlite3
from pathlib import Path

import pytest

from cirdc.cnki import cjk, importers, index, model, pipeline, probe, provision

SAMPLE_REFWORKS = """RT Dissertation/Thesis
SR 1
A1 张明远
A2 王立新
AD 上海交通大学
PB 上海交通大学
T1 基于28nm CMOS工艺的毫米波低噪声放大器研究
M1 微电子学与固体电子学
M3 博士
YR 2024
CL TN432;TN722.3
K1 低噪声放大器;毫米波;CMOS;噪声系数
AB 本文针对毫米波通信前端需求，基于28nm CMOS工艺设计了一款宽带低噪声放大器，实测噪声系数2.1dB。
LK https://kns.cnki.net/kcms2/article/abstract?dbcode=CDFD&filename=1024839201.nh
DS CNKI

RT Dissertation/Thesis
SR 2
A1 李思涵
A2 陈志强
PB 清华大学
T1 高精度逐次逼近型模数转换器关键技术研究
M1 集成电路科学与工程
M3 硕士
YR 2023
CL TN792
K1 逐次逼近型模数转换器;电容失配校准;低功耗
AB 本文提出了一种面向物联网传感节点的高精度低功耗SAR ADC架构与后台校准方法。
LK https://kns.cnki.net/kcms2/article/abstract?dbcode=CMFD&filename=1023718402.nh
DS CNKI
"""

SAMPLE_NOTEFIRST = """<?xml version="1.0" encoding="utf-8"?>
<Bibliographies>
  <Bibliography>
    <Type>博士论文</Type>
    <PrimaryTitle>
      <Title Lang="zh-CHS">低温CMOS量子比特控制电路中的低抖动锁相环设计</Title>
      <Title Lang="en">Low-Jitter PLL Design in Cryo-CMOS Qubit Control Circuits</Title>
    </PrimaryTitle>
    <Authors><Info><FullName>赵宇航</FullName></Info></Authors>
    <Advisors><Info><FullName>刘建国</FullName></Info></Advisors>
    <Publisher>复旦大学</Publisher>
    <Major>集成电路工程</Major>
    <Year>2025</Year>
    <ClassCode>TN432</ClassCode>
    <Keywords>
      <Keyword Lang="zh-CHS">低温CMOS</Keyword>
      <Keyword Lang="zh-CHS">锁相环</Keyword>
      <Keyword Lang="en">Cryo-CMOS</Keyword>
    </Keywords>
    <Abstracts>
      <Abstract Lang="zh-CHS">针对4K低温环境下的硅基量子计算测控需求，研究低相位噪声锁相环芯片。</Abstract>
      <Abstract Lang="en">This thesis studies a low-phase-noise PLL operating at 4K for qubit control.</Abstract>
    </Abstracts>
    <Url>https://kns.cnki.net/kcms2/article/abstract?dbcode=CDFD&amp;filename=1025910003.nh</Url>
  </Bibliography>
</Bibliographies>
"""

SAMPLE_CSV = """题名,作者,导师,学位授予单位,学位级别,学位年度,专业,中图分类号,关键词,摘要
面向存算一体芯片的SRAM宏单元设计,周子墨,林海涛,北京大学,硕士,2024,微电子与固体电子学,TN432,存算一体;SRAM;低功耗,针对边缘AI推理场景设计高能效存算一体SRAM宏单元。
"""


def test_cjk_tokenization_and_bilingual_concepts():
    indexed = cjk.index_text('基于28nm CMOS工艺的低噪声放大器设计')
    assert '低 噪 声 放 大 器' in indexed
    assert '28nm cmos' in indexed
    groups = cjk.parse_query('LNA 芯片', terms='expand')
    expr = cjk.fts_expression(groups)
    assert '"低 噪 声 放 大 器"' in expr
    assert '"lna"' in expr
    assert '"芯 片"' in expr
    exact = cjk.fts_expression(cjk.parse_query('LNA', terms='exact'))
    assert exact == '"lna"'


def test_importers_and_normalization(tmp_path):
    ref_file = tmp_path / 'sample.txt'
    ref_file.write_text(SAMPLE_REFWORKS, encoding='utf-8')
    nf_file = tmp_path / 'sample.xml'
    nf_file.write_text(SAMPLE_NOTEFIRST, encoding='utf-8')
    csv_file = tmp_path / 'sample.csv'
    csv_file.write_text(SAMPLE_CSV, encoding='utf-8-sig')

    ref_records = list(importers.iter_records(ref_file))
    assert len(ref_records) == 2
    first = model.normalize(ref_records[0][0], source=ref_records[0][3], raw_ref=ref_records[0][1], raw_hash=ref_records[0][2])
    assert first['cnki_id'] == 'CDFD:1024839201.nh'
    assert first['degree'] == 'doctoral'
    assert first['institution'] == '上海交通大学'
    assert first['degree_year'] == 2024
    assert first['document']['advisors'] == ['王立新']

    nf_records = list(importers.iter_records(nf_file))
    assert len(nf_records) == 1
    third = model.normalize(nf_records[0][0], source=nf_records[0][3], raw_ref=nf_records[0][1], raw_hash=nf_records[0][2])
    assert third['cnki_id'] == 'CDFD:1025910003.nh'
    assert third['title_en'] == 'Low-Jitter PLL Design in Cryo-CMOS Qubit Control Circuits'
    assert third['degree'] == 'doctoral'

    csv_records = list(importers.iter_records(csv_file))
    assert len(csv_records) == 1
    fourth = model.normalize(csv_records[0][0], source=csv_records[0][3], raw_ref=csv_records[0][1], raw_hash=csv_records[0][2])
    assert fourth['cnki_id'].startswith('CNKI:')
    assert fourth['degree'] == 'master'


def test_local_import_and_chinese_fts_search(tmp_path):
    exports = tmp_path / 'exports'
    exports.mkdir()
    (exports / 'a.txt').write_text(SAMPLE_REFWORKS, encoding='utf-8')
    (exports / 'b.xml').write_text(SAMPLE_NOTEFIRST, encoding='utf-8')
    (exports / 'c.csv').write_text(SAMPLE_CSV, encoding='utf-8-sig')

    config = {
        'raw_root': str(tmp_path / 'data'),
        'state_dir': str(tmp_path / 'state'),
        'index_path': str(tmp_path / 'state' / 'index.sqlite'),
        'database_id': 'cnki-test-fixture',
    }
    res = pipeline.import_local(config, exports)
    assert res['status'] == 'complete'
    assert res['imported'] == 4
    assert res['index']['documents'] == 4
    assert (tmp_path / 'data' / 'metadata' / 'papers.jsonl').is_file()

    # 2-char Chinese search works!
    two_char = index.search(config, '锁相')
    assert len(two_char['results']) == 1
    assert two_char['results'][0]['cnki_id'] == 'CDFD:1025910003.nh'

    # Bilingual IC concept expansion: English "SAR ADC" finds Chinese "逐次逼近型模数转换器"
    bilingual = index.search(config, 'SAR ADC')
    assert len(bilingual['results']) == 1
    assert bilingual['results'][0]['cnki_id'] == 'CMFD:1023718402.nh'

    # Advisor field search
    advisor = index.search(config, '王立新', field='advisor')
    assert len(advisor['results']) == 1
    assert advisor['results'][0]['cnki_id'] == 'CDFD:1024839201.nh'

    # Re-importing same exports is idempotent
    again = pipeline.import_local(config, exports)
    assert again['index']['documents'] == 4


def test_probe_classification_and_no_bypass():
    assert probe.classify_response(200, 'https://kns.cnki.net/verify/home?captchaType=blockPuzzle', '<title>安全验证</title>') == 'captcha_required'
    assert probe.classify_response(403, 'https://search.cnki.com.cn/Search/ListResult', '403 Forbidden') == 'access_restricted'
    assert probe.classify_response(200, 'https://kns.cnki.net/kcms2/article/abstract', '<title>论文</title>') == 'reachable'


def test_provision_refuses_ieee_database_name(tmp_path, monkeypatch):
    import cirdc.profiles as profiles
    monkeypatch.setattr(profiles, 'private_path', lambda p: Path(p).expanduser().resolve())
    cfg = tmp_path / 'cnki.json'
    cfg.write_text(json.dumps({'raw_root': str(tmp_path / 'r'), 'state_dir': str(tmp_path / 's'),
                               'index_path': str(tmp_path / 's' / 'i.sqlite')}))
    with pytest.raises(ValueError):
        provision.prepare(cfg, 'cirdc', '127.0.0.1', 3306, tmp_path / 'out.sql')
    out = provision.prepare(cfg, 'cirdc_cnki_test', '127.0.0.1', 3306, tmp_path / 'out.sql')
    assert out['status'] == 'prepared_not_executed'
    sql = Path(out['sql']).read_text(encoding='utf-8')
    assert 'CREATE DATABASE `cirdc_cnki_test`' in sql
    assert 'GRANT SELECT ON `cirdc_cnki_test`.*' in sql


def test_notefirst_rejects_xxe_entities(tmp_path):
    malicious = tmp_path / 'xxe.xml'
    malicious.write_text(
        '<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
        '<Bibliographies><Bibliography><PrimaryTitle><Title>&xxe;</Title></PrimaryTitle></Bibliography></Bibliographies>',
        encoding='utf-8',
    )
    records = list(importers.iter_records(malicious, fmt='notefirst'))
    # External entity must NOT be resolved to /etc/passwd contents
    for rec, *_ in records:
        assert 'root:' not in (rec.get('title') or '')


def test_real_cnki_refworks_indented_no_space_a1_and_link_doi(tmp_path):
    real_sample = """   RT Dissertation/Thesis
   SR 1
    A1戴锋
   A3 潘中良
   PB 华南师范大学
   T1 三维集成电路热硅通孔的分布研究及热优化管理
   CL 博士
   YR 2026
   IS 09
K1 三维集成电路;热硅通孔;不均匀热源
AB 三维集成电路垂直堆叠热管理研究。
    LA 中文;
   DS CNKI
   LK https://link.cnki.net/doi/10.27154/d.cnki.ghnsu.2026.000131
   DO 10.27154/d.cnki.ghnsu.2026.000131
"""
    path = tmp_path / 'real.txt'
    path.write_text(real_sample, encoding='utf-8')
    recs = list(importers.iter_records(path))
    assert len(recs) == 1
    norm = model.normalize(recs[0][0], source=recs[0][3], raw_ref=recs[0][1], raw_hash=recs[0][2])
    assert norm['author'] == '戴锋'
    assert norm['advisors'] == '潘中良'
    assert norm['institution'] == '华南师范大学'
    assert norm['degree'] == 'doctoral'
    assert norm['db_code'] == 'CDFD'
    assert norm['clc_codes'] is None
    assert norm['cnki_id'] == 'CDFD:d.cnki.ghnsu.2026.000131'
    assert norm['doi'] == '10.27154/d.cnki.ghnsu.2026.000131'
    assert norm['cnki_url'] == 'https://link.cnki.net/doi/10.27154/d.cnki.ghnsu.2026.000131'
