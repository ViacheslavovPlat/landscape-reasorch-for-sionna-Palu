from pathlib import Path
import argparse,collections,datetime,hashlib,json,sys,xml.etree.ElementTree as ET
import requests,rasterio
ROOT=Path(__file__).resolve().parents[1]
def main():
 p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);a=p.parse_args();a.output.mkdir(parents=True,exist_ok=False)
 out=a.output;sources=ROOT/'output/palu_g2_sentinel_20180927';logs=[]
 def save(name,data):
  with (out/name).open('x',encoding='utf8') as f:json.dump(data,f,ensure_ascii=False,indent=2)
 def fetch(name,url):
  now=datetime.datetime.now(datetime.timezone.utc).isoformat();resp=requests.get(url,timeout=(30,60));logs.append({'url':url,'utc':now,'http':resp.status_code,'file':name});resp.raise_for_status()
  with (out/name).open('xb') as f:f.write(resp.content)
  return resp.content
 stac=json.loads((sources/'stac.json').read_text(encoding='utf8'));uri=stac['properties']['s2:product_uri'].removesuffix('.SAFE');url='https://roda.sentinel-hub.com/sentinel-s2-l2a/products/2018/9/27/'+uri+'/metadata.xml'
 data=fetch('product_metadata.xml',url);tree=ET.fromstring(data)
 def values(tag):return [{'value':(e.text or '').strip(),'attributes':e.attrib} for e in tree.iter() if e.tag.split('}')[-1]==tag]
 fields={k:values(k) for k in ['PROCESSING_BASELINE','GENERATION_TIME','PRODUCTION_DEM_TYPE','ESACCI_WaterBodies_Map','ESACCI_LandCover_Map','ESACCI_SnowCondition_Map_Dir']}
 fields['L2A_GIPP']=[{'name':(e.text or '').strip(),'attributes':e.attrib} for e in tree.iter() if e.tag.split('}')[-1]=='GIPP_FILENAME' and (e.text or '').startswith('L2A_')]
 docs={'sen2cor28_manual.pdf':'https://step.esa.int/thirdparties/sen2cor/2.8.0/docs/S2-PDGS-MPC-L2A-SUM-V2.8.pdf','collection0.html':'https://sentinels.copernicus.eu/web/sentinel/sentinel-data-access/sentinel-products/sentinel-2-data-products/collection-0-level-2a','cci_water_record.html':'https://catalogue.ceda.ac.uk/uuid/7e139108035142a9a1ddd96abcdfff36/'}
 for name,u in docs.items():fetch(name,u)
 records=json.loads((ROOT/'output/palu_g2_water167_20261125/pixels.json').read_text(encoding='utf8'));original=json.loads((ROOT/'output/palu_g2_water_20261118/disagree_pixels.json').read_text(encoding='utf8'));lookup={(r['row'],r['col']):r for r in original}
 counts=collections.Counter();table=collections.defaultdict(collections.Counter);cross=[];bad=[]
 with rasterio.open(sources/'scl.tif') as scl:
  for row in records:
   base=lookup[(row['row'],row['col'])];assert base['mask_class']==2
   val=int(next(scl.sample([(row['utm_x_m'],row['utm_y_m'])]))[0]);assert val in [4,5,6,7,8]
   d=row['distance_to_clipped_osm_water_line_m'];bucket='le30' if d<=30 else 'gt30_le100' if d<=100 else 'gt100_le500' if d<=500 else 'gt500'
   state='uncertain' if val in [7,8] else 'agreement_water' if val==6 else 'class_disagreement'
   item={**row,'GEDTM_class':2,'Sentinel_SCL_class':val,'comparison':state,'water_line_distance_range_m':bucket,'not_a_shoreline_distance':True};cross.append(item);counts[state]+=1;table[str(val)][bucket]+=1
   if state=='class_disagreement':bad.append(item)
 save('all_167_points.json',cross);save('class_disagreements.json',bad);save('uncertain_points.json',[r for r in cross if r['comparison']=='uncertain'])
 result={'G2_status':'FAIL','independent_water_confirmation':'NOT RUN','reason':'Actual auxiliary names established; full lineage and cloud-processing configuration not established. SCL is not admitted as independent validation.','product_metadata':fields,'sensing_time_utc':stac['properties']['datetime'],'stac_created_time_not_processing_time':stac['properties']['created'],'counts':dict(counts),'uncertain_fraction':counts['uncertain']/len(records),'class_by_nonoverlapping_distance_ranges':{k:dict(v) for k,v in table.items()},'point_count':len(records),'distances_note':'minimum distance to clipped OSM waterway line, not coastline; source time 2018-09-27; nearest-cell SCL sampling at GEDTM centres','interpretation':'SCL class 5 is NOT_VEGETATED; does not establish bare ground, building absence or treelessness. Class 4 is vegetation, not a forest inventory.','terrain_dense_buildings':'FAIL','open_ground':'PARTIAL: forest mask not independently confirmed','GEER':'NOT RUN: only publication_metadata.json (JSON) retrieved, no geometries or CRS; PMC is not a coordinate source','shoreline_tolerance':'not established: user has not approved','no_overwrite':'output mkdir exist_ok=False runs before any requests; files use exclusive creation; no OSM calls'}
 save('summary.json',result);save('provenance.json',{'status':'internal diagnostic','requests':logs,'input_sha256':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in [sources/'stac.json',sources/'scl.tif',ROOT/'output/palu_g2_water167_20261125/pixels.json',ROOT/'output/palu_g2_water_20261118/disagree_pixels.json']},'script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()})
 save('sha256.json',{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(out.iterdir()) if p.is_file()});print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
