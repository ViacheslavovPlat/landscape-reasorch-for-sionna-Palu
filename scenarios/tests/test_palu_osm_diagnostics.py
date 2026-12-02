"""Explicit synthetic matching cases; no synthetic scene/data replacement."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import geopandas as gpd
from shapely.geometry import box,Point
from diagnose_palu_osm import point_matches

def test_unique_multiple_outside_and_boundary():
    buildings=gpd.GeoDataFrame(geometry=[box(0,0,2,2),box(1,0,3,2)],crs=32750)
    points=gpd.GeoDataFrame(geometry=[Point(0,1),Point(1.5,1),Point(5,5)],crs=32750)
    result=point_matches(points,buildings)
    assert (result['exactly_one'],result['multiple'],result['outside'])==(1,1,1)
    assert result['point_denominator']==3
    assert result['fraction_at_least_one']==2/3

def test_zero_buildings_is_not_missing_response():
    buildings=gpd.GeoDataFrame(geometry=[],crs=32750)
    points=gpd.GeoDataFrame(geometry=[Point(1,1)],crs=32750)
    result=point_matches(points,buildings)
    assert result['outside']==1 and result['fraction_at_least_one']==0

def test_empty_point_denominator_is_undefined():
    empty=gpd.GeoDataFrame(geometry=[],crs=32750)
    result=point_matches(empty,empty)
    assert result['point_denominator']==0 and result['fraction_at_least_one'] is None
