"""해양경찰청_낚시어선 출입항 항포구 위치정보 (data.go.kr 15110649, 이용허락범위 제한 없음) 받아서 표로 — 1회용"""
import re, urllib.request, zipfile, io, json, os, glob
UA = {'User-Agent': 'Mozilla/5.0'}
html = urllib.request.urlopen(urllib.request.Request('https://www.data.go.kr/data/15110649/fileData.do', headers=UA), timeout=60).read().decode('utf-8', 'replace')
ids = sorted(set(re.findall(r"(FILE_\d{9,})", html))); print('file ids', ids[:5])
sns = re.findall(r"fileDetailSn\D{0,5}(\d+)", html)[:3]; print('sn', sns)
open('page.html', 'w').write(html)
got = None
for fid in ids:
    for sn in ['1'] + sns:
        for url in [f'https://www.data.go.kr/cmm/cmm/fileDownload.do?atchFileId={fid}&fileDetailSn={sn}', f'https://www.data.go.kr/cmm/cmm/fileDownload.do?atchFileId={fid}&fileDetailSn={sn}&insertDataPrcus=N']:
            try:
                b = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120).read()
                print(url[-60:], len(b), b[:4])
                if b[:2] == b'PK': got = b; break
            except Exception as e: print('fail', url[-50:], e)
        if got: break
    if got: break
os.makedirs('kcg', exist_ok=True)
if got:
    zipfile.ZipFile(io.BytesIO(got)).extractall('kcg')
print(glob.glob('kcg/**', recursive=True))
import shapefile
shp = [p for p in glob.glob('kcg/**/*.shp', recursive=True)]
rows = []
for p in shp:
    for enc in ['utf-8', 'cp949']:
        try:
            r = shapefile.Reader(p, encoding=enc); fields = [f[0] for f in r.fields[1:]]
            for sr in r.iterShapeRecords():
                pt = sr.shape.points[0] if sr.shape.points else None
                rows.append({'f': dict(zip(fields, [str(x) for x in sr.record])), 'xy': pt})
            print(p, enc, 'fields', fields, 'n', len(rows), 'prj', open(p[:-4] + '.prj').read()[:200] if os.path.exists(p[:-4] + '.prj') else '')
            break
        except Exception as e: print('read fail', enc, e); rows = []
json.dump(rows, open('kcg_ports.json', 'w'), ensure_ascii=False)
