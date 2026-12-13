"""동해 항구 후보 뽑기 (OSM · © OpenStreetMap 기여자 ODbL) — 사람이 보고 고르기 위한 1회용"""
import json, subprocess, os
from shapely.geometry import shape, Point
BB = (128.3, 35.3, 131.0, 38.75)
subprocess.run('wget -q --timeout=60 --tries=5 https://download.geofabrik.de/asia/south-korea-latest.osm.pbf -O kr.pbf', shell=True, check=True)
subprocess.run(f'osmium extract -b {BB[0]},{BB[1]},{BB[2]},{BB[3]} kr.pbf -o east.pbf --overwrite -s smart', shell=True, check=True)
flt = 'nwr/harbour nwr/leisure=marina nwr/man_made=pier,breakwater nwr/landuse=harbour nwr/seamark:type=harbour nwr/amenity=ferry_terminal nwr/place nwr/industrial=port'
subprocess.run(f'osmium tags-filter east.pbf {flt} -o sel.pbf --overwrite', shell=True, check=True)
subprocess.run('osmium export sel.pbf -f geojsonseq -o sel.geojsonseq --overwrite', shell=True, check=True)
subprocess.run('osmium tags-filter kr.pbf r/boundary=administrative -o adm.pbf --overwrite', shell=True, check=True)
subprocess.run('osmium export adm.pbf -f geojsonseq -o adm.geojsonseq --overwrite --geometry-types=polygon', shell=True, check=True)
adm = []
for ln in open('adm.geojsonseq'):
    f = json.loads(ln.strip('\x1e'))
    p = f['properties']
    if p.get('admin_level') in ('4', '6') and p.get('name'):
        try: adm.append((p['admin_level'], p['name'], shape(f['geometry'])))
        except Exception: pass
def where(la, lo):
    pt = Point(lo, la); r = {}
    for lv, nm, g in adm:
        if g.bounds[0] <= lo <= g.bounds[2] and g.bounds[1] <= la <= g.bounds[3] and g.contains(pt): r[lv] = nm
    return r.get('4', ''), r.get('6', '')
out = []
for ln in open('sel.geojsonseq'):
    f = json.loads(ln.strip('\x1e')); p = f['properties']; nm = p.get('name') or p.get('name:ko')
    if not nm: continue
    try: c = shape(f['geometry']).representative_point()
    except Exception: continue
    if not (BB[0] <= c.x <= BB[2] and BB[1] <= c.y <= BB[3]): continue
    keys = {k: p[k] for k in ('harbour', 'leisure', 'man_made', 'landuse', 'seamark:type', 'amenity', 'place', 'industrial') if k in p}
    if 'place' in keys and not any(s in nm for s in ('항', '포구', '나루', '선착장')): continue
    sd, sg = where(c.y, c.x)
    out.append([nm, round(c.y, 5), round(c.x, 5), sd, sg, keys])
json.dump(out, open('east_ports.json', 'w'), ensure_ascii=False, indent=0)
print('후보', len(out))
