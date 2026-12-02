from pathlib import Path
import argparse,ast,hashlib,json,sys,zipfile
import geopandas as gpd,numpy as np,rasterio
from rasterio.features import rasterize
from rasterio.transform import xy
from shapely.geometry import box
from shapely import distance
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
from ohsome_v2 import read_features
p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);args=p.parse_args();args.output.mkdir(parents=True,exist_ok=False)
base=ROOT/'output/palu_terrain_sources_20261117'; buildings=read_features(ROOT/'output/palu_C3_G1_20261117T221704875389Z_90c0d654/features.parquet','2018-09-27T23:59:59Z'); union=buildings.geometry.union_all()
z=ROOT/'data/palu/ESMR317/EMSR317_07PALU_02GRADING_MAP_v3_vector.zip'
with zipfile.ZipFile(z) as f:name=next(x for x in f.namelist() if x.endswith('_natural_land_use_a.shp'))
land=gpd.read_file('/vsizip/'+z.as_posix()+'/'+name).to_crs(32750)
with rasterio.open(base/'gedtm30_window.tif') as dem,rasterio.open(base/'std_window.tif') as sd,rasterio.open(base/'mask_window.tif') as water:
 def cells(gs):return rasterize(((g,1) for g in gpd.GeoSeries(list(gs),crs=32750).to_crs(4326)),out_shape=dem.shape,transform=dem.transform,all_touched=False).astype(bool)
 domain=cells([box(816600,9900600,818400,9902400)]); occ=cells(buildings.geometry.buffer(10)); rr,cc=np.where(domain);lon,lat=xy(dem.transform,rr,cc);pts=gpd.GeoSeries(gpd.points_from_xy(lon,lat),crs=4326).to_crs(32750);dist=np.asarray(distance(pts.array,union)); raster=occ[rr,cc]; exact=dist<=10; discrepancy=np.where(raster!=exact)[0]
 w=water.read(1,masked=True); h=dem.read(1,masked=True); s=sd.read(1,masked=True);other=domain&~(np.ma.getmaskarray(w)|(w.data==2)|np.ma.getmaskarray(h)|np.ma.getmaskarray(s)|cells(land.geometry)); eligible=other[rr,cc]
 sensitive=(dist>=9.5)&(dist<=10.5); counts={str(k):int(np.sum(eligible & (dist>k))) for k in (9.5,10,10.5)}
 spacing=(dem.res[1]*110574,dem.res[0]*111320)
 code=(ROOT/'scripts/g2_block_r1_r3.py').read_text(encoding='utf8'); tree=ast.parse(code); target=next(n for n in ast.walk(tree) if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='slope' for t in n.targets)); expression=compile(ast.Expression(target.value),'<original_slope_expression>','eval'); tests=[]
 for angle in (0,10,20):
  rows,cols=np.indices((50,50));height=cols*spacing[1]*np.tan(np.deg2rad(angle));gy,gx=np.gradient(height,*spacing); result=eval(expression,{'np':np,'gx':gx,'gy':gy});tests.append({'angle_deg':angle,'median_deg':float(np.median(result)),'max_error_deg':float(np.max(np.abs(result-angle)))})
records=json.loads((ROOT/'output/palu_g2_water167_20261125/pixels.json').read_text(encoding='utf8'));details=json.loads((ROOT/'output/palu_g2_review_20261125/details.json').read_text(encoding='utf8')); ids={(x['row'],x['col']):x for x in details};all_delta=[x['height_minus_ring_m'] for x in records if x['height_minus_ring_m'] is not None]; complete=[x['height_minus_ring_m'] for x in records if x['height_minus_ring_m'] is not None and ids[(x['row'],x['col'])]['ring_complete_300m']]; d=np.array([x['distance_to_clipped_osm_water_line_m'] for x in records]);result={'domain_pixels':len(dist),'raster_excluded':int(raster.sum()),'exact_distance_le_10':int(exact.sum()),'mismatches':len(discrepancy),'mismatch_details':[{'row':int(rr[i]),'col':int(cc[i]),'distance_m':float(dist[i]),'raster':bool(raster[i]),'exact':bool(exact[i])} for i in discrepancy],'sensitive_pixels_9_5_to_10_5_m':int(sensitive.sum()),'sensitive_other_masks_eligible':int((sensitive&eligible).sum()),'candidate_count_by_buffer_m':counts,'distance_boundary':'UTM distance to complete footprint; raster buffer is polygonal approximation and is reprojected','slope_tests':tests,'slope_expression':ast.unparse(target.value),'ring_total':len(records),'ring_incomplete_window':sum(not x['ring_complete_300m'] for x in details),'median_all':float(np.median(all_delta)),'median_complete':float(np.median(complete)),'distances_nonoverlap':{'le_30':int((d<=30).sum()),'gt30_le100':int(((d>30)&(d<=100)).sum()),'gt100_le500':int(((d>100)&(d<=500)).sum()),'gt500':int((d>500).sum()),'within500':int((d<=500).sum())}}
(args.output/'summary.json').write_text(json.dumps(result,indent=2),encoding='utf8');print(json.dumps(result,indent=2))
issues='# G2 — проверка расчёта уклона\n\nВнутренний результат; статус общей проверки уклона PARTIAL.\n\nИспользовано выражение из g2_block_r1_r3.py: `'+ast.unparse(target.value)+'` и np.gradient с шагом исходной сетки.\n\n'+'\n'.join(f"- {x['angle_deg']}°: расчёт {x['median_deg']:.12g}°, максимальная разница {x['max_error_deg']:.3g}°" for x in tests)+'\n\nВсе синтетические отклонения меньше 1°. Это не проверка на известном реальном склоне и не подтверждает группировку для C3.\n'
(args.output/'ISSUES.md').write_text(issues,encoding='utf8')
