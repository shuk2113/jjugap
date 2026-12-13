"""동해 조위관측소 1년치 시간별 실측 조위 받기 (국립해양조사원 조위관측소 최신 관측데이터 dtRecent · 공공누리 1유형)
→ .github/data/tide_east/<관측소>.json  {code, name, lat, lon, h: {'YYYYMMDDHH': cm}}  — 물때 조화상수 맞추기용 (2026-12-13)
이미 받은 날은 건너뛰고 이어 받는다. 키는 로그·파일에 남기지 않는다."""
import os, re, json, time, urllib.request, urllib.parse
from datetime import datetime, timedelta, timezone
K = re.sub(r'\s+', '', os.environ.get('DATA_GO_KR_KEY', ''))
U = 'https://apis.data.go.kr/1192136/dtRecent/GetDTRecentApiService'
CODES = ['DT_0012', 'DT_0006', 'DT_0057', 'DT_0011', 'DT_0091', 'DT_0013', 'DT_0020']
D = '.github/data/tide_east'; os.makedirs(D, exist_ok=True)
end = datetime.now(timezone(timedelta(hours=9))).date() - timedelta(days=1)
days = [end - timedelta(days=i) for i in range(370)]
calls = 0
for code in CODES:
    p = os.path.join(D, code + '.json')
    S = json.load(open(p)) if os.path.exists(p) else {'code': code, 'h': {}, 'none': []}
    have = {k[:8] for k in S['h']} | set(S['none'])
    for d in days:
        ds = d.strftime('%Y%m%d')
        if ds in have: continue
        q = urllib.parse.urlencode({'obsCode': code, 'type': 'json', 'reqDate': ds, 'min': 60, 'numOfRows': 30, 'pageNo': 1})
        r = None
        for t in range(3):
            try: r = urllib.request.urlopen(f'{U}?serviceKey={K}&{q}', timeout=15).read().decode('utf-8', 'replace'); break
            except Exception: time.sleep(2 + 3 * t)
        calls += 1
        try:
            j = json.loads(r); its = j['body']['items']['item']
            for it in its:
                v = it.get('bscTdlvHgt')
                if v is not None: S['h'][it['obsrvnDt'].replace('-', '').replace(' ', '').replace(':', '')[:10]] = v
            S.setdefault('name', its[0].get('obsvtrNm')); S.setdefault('lat', its[0].get('lat')); S.setdefault('lon', its[0].get('lot'))
        except Exception:
            S['none'].append(ds)
        if calls % 50 == 0: json.dump(S, open(p, 'w'), ensure_ascii=False, separators=(',', ':'))
    json.dump(S, open(p, 'w'), ensure_ascii=False, separators=(',', ':'))
    print(code, S.get('name'), '시간', len(S['h']), '빈 날', len(S['none']), flush=True)
    if os.environ.get('GITHUB_ACTIONS'):   # 관측소 하나마다 올려 두기 (시간 초과로 끊겨도 받은 만큼은 남게)
        import subprocess
        subprocess.run('git config user.name "github-actions[bot]"; git config user.email "github-actions[bot]@users.noreply.github.com"; '
                       f'git add {p} && git commit -qm "동해 조위 {code}" && for i in 1 2 3; do git pull -q --rebase && git push -q && break; sleep 5; done', shell=True)
print('호출', calls)
