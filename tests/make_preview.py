#!/usr/bin/env python3
import hashlib
import shutil
import struct
import sys
import zlib
from pathlib import Path
import support
def _chunk(tag, data):
    return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)
def _png(w, h, top, bottom):
    rows = []
    for y in range(h):
        r = y / max(1, h - 1)
        c = bytes(int(top[i] + (bottom[i] - top[i]) * r) for i in range(3))
        rows.append(b'\x00' + c * w)
    return b'\x89PNG\r\n\x1a\n' + _chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)) + _chunk(b'IDAT', zlib.compress(b''.join(rows), 9)) + _chunk(b'IEND', b'')
DEMO = {
    'bilibili': [('示例科技观察', '1000001', [('芯片这十年：从追赶到并跑', '一次把架构、制程与生态讲清楚。'), ('为什么手机影像越来越像相机', '传感器、算法与光学三家合流。'), ('本期答疑：关于续航的十个误解', '从电池化学到系统调度，逐条拆。')]), ('手作小院', '1000002', [('用旧木料做一张小边桌', '没有电动工具也能完成的版本。'), ('院子里的秋天：播种到收获', '记录九月的每一次浇水。')])],
    'rss': [('产品笔记', 'https://example.com/feed', [('把需求写成验收标准', '写不清楚的需求，最后都会变成返工。'), ('小团队的版本节奏', '两周一次，但每次都能交付。')])],
}
def main(argv):
    out = Path(argv[0]).resolve() if argv else Path(support.SKILL_ROOT).parent / 'preview'
    root = support.temp_skill()
    try:
        m = support.import_scripts(root)
        models, db, date = m['models'], m['database'], m['models'].today_str()
        covers = root / 'database' / 'covers'
        covers.mkdir(parents=True, exist_ok=True)
        people, members, snapshots = [], [], []
        for idx, (name, uid, posts) in enumerate(DEMO['bilibili']):
            people.append({'platform': 'bilibili', 'name': name, 'uid': uid, 'enabled': True})
            members.append('bilibili:%s' % uid)
            rows = []
            for i, (title, summary) in enumerate(posts):
                png = _png(480, 270, (36, 62, 120) if idx == 0 else (110, 60, 40), (18, 24, 38))
                digest = hashlib.sha1(png).hexdigest()
                (covers / ('%s.png' % digest)).write_bytes(png)
                rows.append(models.Item(id='demo-%s-%d' % (uid, i), source='bilibili', title=title, summary=summary, url='https://www.bilibili.com/video/BV1demo%s%d' % (uid, i), author=name, owner_id=uid, published_at=support.at_local(date, 19 - i * 2), cover_file='covers/%s.png' % digest))
            snapshots.append(('bilibili', 'bilibili:%s' % uid, name, rows))
        for name, url, posts in DEMO['rss']:
            ident = models.person_identity('rss', url=url)
            people.append({'platform': 'rss', 'name': name, 'url': url, 'enabled': True})
            rows = [models.Item(id='demo-rss-%d' % i, source='rss', title=t, summary=s, url='https://example.com/blog/post-%d' % i, author=name, owner_id=ident, published_at=support.at_local(date, 11 - i)) for i, (t, s) in enumerate(posts)]
            snapshots.append(('rss', ident, name, rows))
        hot = [models.Item(id='demo-hot-%d' % i, source='douyin_hot', title=w, url='https://www.douyin.com/search/%s' % w, published_at=support.at_local(date, 12)) for i, w in enumerate(['秋天的第一杯奶茶', '国产大模型新版本', '高铁新线路开通', '年度最佳游戏', '城市夜骑路线', '家常菜一百种做法'])]
        support.write_config(root, people=people, zones=[{'name': '科技', 'members': members}, {'name': '生活', 'members': ['bilibili:1000002']}])
        cfg = m['config'].load_config(root)
        for src, key, name, rows in snapshots:
            db.write_snapshot(src, key, name, rows, support.at_local(date, 8), root)
        db.write_snapshot('douyin_hot', 'hot', '抖音热榜', hot, support.at_local(date, 8), root)
        page = m['render'].build_page(cfg, date, root)
        m['search'].refresh(root)
        if out.exists():
            shutil.rmtree(str(out))
        shutil.copytree(str(root / 'result'), str(out))
        print('预览已生成：%s' % out)
        print('打开：%s' % (out / page['name'] / 'index.html'))
        return 0
    finally:
        support.drop_skill(root)
if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
