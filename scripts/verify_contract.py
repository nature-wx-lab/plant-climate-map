#!/usr/bin/env python3
"""Verify the source and browser-facing contract for Plant Climate Mesh."""

from __future__ import annotations

import hashlib
import gzip
import json
import re
import struct
import subprocess
import unicodedata
from pathlib import Path
from unittest.mock import patch

from build_deployment_manifest import japan_files, place_search_files, plant_outline_files
from verify_deployed_pages import EXPECTED_FILES as PUBLIC_FILES
from plant_catalog import load_plant_catalog, origin_comparison_files, plant_catalog_files, reference_location_files


ROOT = Path(__file__).resolve().parents[1]
JAPAN_FILES = set(japan_files(ROOT))
PLANT_OUTLINE_FILES = set(plant_outline_files(ROOT))
PLANT_HEADER = json.loads((ROOT / 'data/plants.json').read_text())
PLANT_CATALOG_FILES = set(plant_catalog_files(ROOT) + reference_location_files(PLANT_HEADER)
                          + origin_comparison_files(PLANT_HEADER))
PLACE_SEARCH_FILES = set(place_search_files(ROOT))
CLIMATE_LAYER_KEYS = ("temperature", "precipitation", "humidity", "solar")
CLIMATE_LAYER_PERIODS = ("annual",) + tuple(f"{month:02d}" for month in range(1, 13))
CLIMATE_LAYER_FILES = {
    f"data/climate-layers/{key}-{period}.png"
    for key in CLIMATE_LAYER_KEYS
    for period in CLIMATE_LAYER_PERIODS
}
SOURCE_FILES = {
    ".githooks/pre-push",
    ".github/workflows/pages.yml",
    ".github/workflows/privacy-gate.yml",
    ".gitignore",
    ".nojekyll",
    "404.html",
    "README.md",
    "THIRD_PARTY_NOTICES.md",
    "app.js",
    "globe.js",
    "map-context.js",
    "geography.js",
    "data/geography.json",
    "vendor/d3-array-3.2.4.min.js",
    "vendor/d3-geo-3.1.1.min.js",
    "vendor/d3-array-LICENSE.txt",
    "vendor/d3-geo-LICENSE.txt",

    "data/koppen-geiger-1991-2020.png",
    "data/world-50m.geojson",
    "data/plants.json",
    "data/plant-outlines.json",
    "data/plant-outlines-bulbs.json",
    "index.html",
    "robots.txt",
    "scripts/build_deployment_manifest.py",
    "scripts/build_climate_layers.py",
    "scripts/build_plant_outlines.py",
    "scripts/build_plant_representatives.py",
    "scripts/build_geography.py",
    "scripts/build_place_search.py",
    "scripts/build_japan_1km.py",
    "scripts/build_japan_humidity.py",
    "scripts/climate_layers_requirements.txt",
    "scripts/privacy_gate.py",
    "scripts/plant_catalog.py",
    "scripts/verify_contract.py",
    "scripts/verify_deployed_pages.py",
    "sitemap.xml",
    "styles.css",
    "data/climate-layers/manifest.json",
} | CLIMATE_LAYER_FILES | JAPAN_FILES | PLANT_OUTLINE_FILES | PLANT_CATALOG_FILES | PLACE_SEARCH_FILES
DEPLOY_FILES = {
    "404.html",
    "app.js",
    "globe.js",
    "map-context.js",
    "geography.js",
    "data/geography.json",
    "vendor/d3-array-3.2.4.min.js",
    "vendor/d3-geo-3.1.1.min.js",
    "vendor/d3-array-LICENSE.txt",
    "vendor/d3-geo-LICENSE.txt",

    "data/koppen-geiger-1991-2020.png",
    "data/world-50m.geojson",
    "data/plants.json",
    "data/plant-outlines.json",
    "data/plant-outlines-bulbs.json",
    "index.html",
    "robots.txt",
    "sitemap.xml",
    "styles.css",
    "data/climate-layers/manifest.json",
} | CLIMATE_LAYER_FILES | JAPAN_FILES | PLANT_OUTLINE_FILES | PLANT_CATALOG_FILES | PLACE_SEARCH_FILES


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def all_coordinates(value: object):
    if isinstance(value, list) and len(value) >= 2 and all(isinstance(item, (int, float)) for item in value[:2]):
        yield value
    elif isinstance(value, list):
        for child in value:
            yield from all_coordinates(child)



def verify_plant_chunk_loading() -> None:
    """A broken or incomplete chunk must never expose a partial plant list."""
    root = Path('/catalog-fixture')
    main = {'schema':1, 'plants':[{'id':'first','taxonRank':'species'}],
            'plantFiles':['plants-2.json'], 'plantCount':2}
    extra = {'schema':1, 'plants':[{'id':'second'}]}
    def read(path, *args, **kwargs):
        if str(path) not in documents:
            raise FileNotFoundError(str(path))
        return json.dumps(documents[str(path)])
    documents = {str(root/'data/plants.json'):main, str(root/'data/plants-2.json'):extra}
    with patch.object(Path, 'read_text', read):
        require([p['id'] for p in load_plant_catalog(root)['plants']] == ['first','second'], 'chunk order lost')
        location_chunk = str(root/'data/plant-reference-locations-1.json')
        documents[str(root/'data/plants.json')] = main | {'referenceLocationFiles':['plant-reference-locations-1.json']}
        documents[location_chunk] = {'schema':1, 'referenceLocations':{
            'first': {'basis':'native-reference', 'latitude':35, 'longitude':135,
                      'note':'Documented habitat', 'sourceUrl':'https://example.org/species',
                      'evidenceUrl':'https://example.org/place'}}}
        require('first' in load_plant_catalog(root)['referenceLocations'], 'split reference location missing')
        documents[str(root/'data/plants.json')]['referenceLocations'] = documents[location_chunk]['referenceLocations']
        try:
            load_plant_catalog(root)
        except ValueError:
            pass
        else:
            raise AssertionError('duplicate split reference location accepted')
        del documents[location_chunk]
        for mutation in ({'plantFiles':['../private.json']}, {'plantFiles':['plants-2.json','plants-2.json']},
                         {'plantFiles':[{}]}, {'plantCount':3}):
            documents[str(root/'data/plants.json')] = main | mutation
            try:
                load_plant_catalog(root)
            except ValueError:
                pass
            else:
                raise AssertionError('invalid plant catalog chunks accepted')
        documents[str(root/'data/plants.json')] = main
        for rows in ([{'id':'first'}], [{'id':''}], [{'id':42}], [None]):
            documents[str(root/'data/plants-2.json')] = {'schema':1,'plants':rows}
            try:
                load_plant_catalog(root)
            except ValueError:
                pass
            else:
                raise AssertionError('invalid or duplicate plant record accepted')
        market = {'id':'retail','taxonRank':'market-name','originKind':'unresolved',
                  'nativeAreas':[],'regionCodes':[],'sourceLabel':'Nursery','reference':{'stars':1}}
        documents[str(root/'data/plants-2.json')] = {'schema':1,'plants':[market]}
        require(load_plant_catalog(root)['plants'][-1]['id'] == 'retail', 'documented market name rejected')
        for change in ({'nativeAreas':['Korea']},{'regionCodes':['KOR']},{'originKind':'native'},
                       {'relatedPlantId':'missing','relatedEvidenceUrl':'https://example.org/plant'}):
            documents[str(root/'data/plants-2.json')] = {'schema':1,'plants':[market | change]}
            try:
                load_plant_catalog(root)
            except ValueError:
                pass
            else:
                raise AssertionError('inherited range or invalid related taxon accepted')
        documents[str(root/'data/plants-2.json')] = {'schema':1,'plants':[market]}
        point = {'basis':'species', 'latitude':37, 'longitude':127, 'note':'Reference species range',
                 'sourceUrl':'https://example.org/range', 'evidenceUrl':'https://example.org/identity'}
        specimen = point | {'basis':'native-specimen'}
        documents[str(root/'data/plants.json')] = main | {'referenceLocations': {'retail': point, 'first': specimen}}
        require(load_plant_catalog(root)['referenceLocations']['retail'] == point, 'documented point rejected')
        require(load_plant_catalog(root)['referenceLocations']['first'] == specimen, 'native specimen rejected')
        group_point = point | {'basis':'group-reference'}
        documents[str(root/'data/plants-2.json')] = {'schema':1,'plants':[{'id':'group','taxonRank':'horticultural-group'}]}
        documents[str(root/'data/plants.json')] = main | {'referenceLocations': {'group': group_point}}
        require(load_plant_catalog(root)['referenceLocations']['group'] == group_point, 'outdoor cultivation reference rejected')
        documents[str(root/'data/plants-2.json')] = {'schema':1,'plants':[market]}
        for invalid in ({'missing': point}, {'retail': point | {'latitude': 90}}, {'retail': specimen},
                        {'first': point}, {'retail': group_point}, {'retail': point | {'basis': 'guess'}}):
            documents[str(root/'data/plants.json')] = main | {'referenceLocations': invalid}
            try:
                load_plant_catalog(root)
            except ValueError:
                pass
            else:
                raise AssertionError('invalid documented reference point accepted')
        documents[str(root/'data/plants.json')] = main
        del documents[str(root/'data/plants-2.json')]
        try:
            load_plant_catalog(root)
        except FileNotFoundError:
            pass
        else:
            raise AssertionError('missing plant chunk accepted')
    program = r'''
const assert=require('node:assert/strict'),fs=require('node:fs');
const app=fs.readFileSync(process.argv[1],'utf8');
const source=app.match(/^  async function loadPlantCatalog\([\s\S]*?^  }/m)[0];
const labels=app.match(/^  const originComparisonLabels = new Map\([\s\S]*?^  \]\);/m)[0];
const normalize=app.match(/^  function normalizePlantSearch\([\s\S]*?^  }/m)[0];
const AsyncFunction=Object.getPrototypeOf(async function(){}).constructor;
const run=new AsyncFunction('fetch','state','elements','document','renderPlantResults','plantMatchesCategory','pickupById','PLANT_PICKUP_GROUPS',labels+'\n'+normalize+'\n'+source+'\nawait loadPlantCatalog();');
const plant=id=>({id,name:id,taxonRank:'species',scientificName:id,aliases:[],category:'garden',reference:{stars:4,reason:'provisional',sourceUrl:'https://example.org/garden'},sourceUrl:'https://example.org/taxon',regionCodes:['KOR'],nativeAreas:['Korea']});
async function check(change={}) {
 const main={schema:1,plants:[plant('first')],plantFiles:['plants-2.json'],plantCount:2,categories:[{id:'tropical',label:'Tropical'},{id:'garden',label:'Garden'}],outlineFiles:['plant-outlines.json'],regionSource:{sha256:'fixed'}};
 const shard={schema:1,plants:[plant('second')]};
 if(change.main)Object.assign(main,change.main);if(change.shard)Object.assign(shard,change.shard);
 const calls=[],state={plants:[]};let rendered=0;
 const elements={plantCategory:{options:[{},{}],disabled:true,append(){}},plantSearch:{disabled:true},plantCatalogCount:{},plantResultCount:{}};
 const fetch=async url=>{calls.push(url);let data;
  if(url.includes('/plants.json?'))data=main;
  else if(url.includes('/plants-2.json?')){if(change.missing)return {ok:false,status:404};data=shard;}
  else if(url.includes('/plant-reference-locations-1.json?')){
   if(!change.locations)return {ok:false,status:404};data={schema:1,referenceLocations:change.locations};
  }
  else if(url.includes('/plant-origin-comparisons-1.json?')){
   if(!change.origins)return {ok:false,status:404};data={schema:1,originComparisons:change.origins};
  }
  else if(url.includes('/plant-outlines.json?'))data={schema:1,sourceSha256:'fixed',plantKeys:{first:'KOR',second:'KOR'},outlines:{KOR:{rings:[]}}};
  else throw Error('unexpected fetch '+url);
  return {ok:true,json:async()=>structuredClone(data)};
 };
 const groups={garden:[['first','First']],tropical:[['second','ピックアップ']]};
 const pickupById=new Map(Object.entries(groups).flatMap(([category,entries])=>entries.map(([id,name])=>[id,{category,name}])));
 await run(fetch,state,elements,{createElement:()=>({})},()=>rendered++,()=>true,pickupById,groups);
 return {calls,state,elements,rendered};
}
(async()=>{
 const good=await check();assert.deepEqual(good.state.plants.map(p=>p.id),['first','second']);assert.equal(good.rendered,1);assert.equal(good.elements.plantSearch.disabled,false);
 assert.deepEqual(good.state.pickupPlants.map(p=>p.id),['second','first']);
 assert.equal(good.elements.plantCategory.value,'pickup');
 assert.deepEqual(good.elements.plantCategory.options.map(option=>option.textContent),['すべて（2）','おすすめピックアップ（2）']);
 assert.ok(good.state.pickupPlants[0].searchText.includes('ピックアップ'));
 const retail={...plant('retail'),scientificName:'',taxonRank:'market-name',originKind:'unresolved',sourceLabel:'Nursery',nativeAreas:[],regionCodes:[],reference:{stars:1,reason:'market identity',sourceUrl:'https://example.org/plant'}};
 const point={basis:'cultivar-origin',latitude:36,longitude:138,note:'Breeding site',sourceUrl:'https://example.org/source',evidenceUrl:'https://example.org/map'};
 assert.equal((await check({shard:{plants:[retail]}})).state.plants.length,2);
 assert.equal((await check({shard:{plants:[{...retail,relatedPlantId:'first',relatedEvidenceUrl:'https://example.org/plant'}]}})).state.plants.length,2);
 const specimen={...point,basis:'native-specimen'};
 const documented=await check({main:{referenceLocations:{retail:point,first:specimen}},shard:{plants:[retail]}});
 const split={referenceLocationFiles:['plant-reference-locations-1.json']};
 assert.deepEqual((await check({main:split,locations:{first:specimen}})).state.plantReferenceLocations.get('first'),specimen);
 assert.equal((await check({main:split})).state.plants.length,0);
 assert.equal((await check({main:{...split,referenceLocations:{first:specimen}},locations:{first:specimen}})).state.plants.length,0);
 assert.deepEqual(documented.state.plantReferenceLocations.get('retail'),point);
 assert.deepEqual(documented.state.plantReferenceLocations.get('first'),specimen);
 const audit={originComparisonFiles:['plant-origin-comparisons-1.json']};
 const auditedPoint={...specimen,taxon:'Accepted species'};
 const auditedLink={targetId:'first',evidenceUrl:point.evidenceUrl};
 const actual=await check({main:audit,origins:{first:auditedPoint,second:auditedLink}});
 assert.deepEqual(actual.state.plantOriginComparisons.get('first'),auditedPoint);
 assert.deepEqual(actual.state.plantOriginComparisons.get('second'),auditedLink);
 assert.ok(actual.state.plantsById.get('first').searchText.includes('acceptedspecies'));
 assert.equal((await check({main:audit,origins:{first:null}})).state.plantOriginComparisons.get('first'),null);
 for (const origins of [{first:auditedLink},{first:null,second:auditedLink},{first:{...auditedPoint,longitude:181}}]) {
  assert.equal((await check({main:audit,origins})).state.plants.length,0);
 }
 const group={...retail,id:'group',taxonRank:'horticultural-group'};
 const groupPoint={...point,basis:'group-reference'};
 assert.deepEqual((await check({main:{referenceLocations:{group:groupPoint}},shard:{plants:[group]}})).state.plantReferenceLocations.get('group'),groupPoint);
 assert.equal((await check({main:{referenceLocations:{retail:groupPoint}},shard:{plants:[retail]}})).state.plants.length,0);
 const wrongRank=await check({main:{referenceLocations:{first:point}},shard:{plants:[retail]}});
 assert.equal(wrongRank.state.plants.length,0);
 const unsafePoint=await check({main:{referenceLocations:{retail:{...point,sourceUrl:'http://example.org'}}},shard:{plants:[retail]}});
 assert.equal(unsafePoint.state.plants.length,0);
 for(const mutation of [{regionCodes:['KOR']},{nativeAreas:['Korea']},{originKind:'native'},{sourceLabel:''},{relatedPlantId:'missing',relatedEvidenceUrl:'https://example.org/plant'},{relatedPlantId:'retail',relatedEvidenceUrl:'https://example.org/plant'}]) {
  const bad=await check({shard:{plants:[{...retail,...mutation}]}});assert.equal(bad.state.plants.length,0);assert.equal(bad.rendered,0);
 }
 for(const change of [{missing:true},{shard:{schema:2}},{shard:{plants:[plant('first')]}},{shard:{plants:[plant(42)]}},{main:{plantCount:3}},{main:{plantFiles:['../private.json']}}]){
  const bad=await check(change);assert.equal(bad.state.plants.length,0);assert.equal(bad.rendered,0);assert.equal(bad.elements.plantSearch.disabled,true);assert.equal(bad.elements.plantCatalogCount.textContent,'読込エラー');assert.ok(!bad.calls.some(x=>x.includes('../')));
 }
 console.log('PLANT_CHUNKS_ORDER_MISSING_DUPLICATE_COUNT_PATH_FAILURES_OK');
})().catch(e=>{console.error(e);process.exit(1)});
'''
    subprocess.run(['node','-e',program,str(ROOT/'app.js')],check=True)


def verify_map_context() -> None:
    """Test actual tile coordinates, bounded requests, elevation and stale responses."""
    program = r'''
const assert=require("node:assert/strict"),fs=require("node:fs"),vm=require("node:vm");
const pending=[],context={drawImage(){},getImageData(){return {data:new Uint8ClampedArray(256*256*4)};},clearRect(){},putImageData(){}};
class FakeImage {set src(url){this.url=url;if(url)pending.push(this);}}
const sandbox={window:{},Image:FakeImage,document:{createElement:()=>({getContext:()=>context})},Math,Map,Set,Promise,JSON,setTimeout,clearTimeout};
vm.createContext(sandbox);vm.runInContext(fs.readFileSync(process.argv[1]+"/map-context.js","utf8"),sandbox);
const Maps=sandbox.window.PlantMapContext,{plan,source,elevation,elevationColor}=Maps.coordinates;
const tokyo={x:Math.floor((139.76+180)/360*2**18),y:Math.floor((.5-Math.log(Math.tan(Math.PI/4+35.68*Math.PI/360))/(2*Math.PI))*2**18),z:18};
for(const mode of ["detail","photo","mono","color"]) {
  const item=source(mode,tokyo);assert.ok(item.url.startsWith("https://cyberjapandata.gsi.go.jp/xyz/"));
  assert.equal(item.z,{detail:18,photo:18,mono:16,color:15}[mode]);
  const global=source(mode,tokyo,true);assert.equal(global.z,8);
  assert.ok(global.crop.every(v=>Number.isFinite(v)&&v>=0&&v<=256));
}
assert.equal(source("detail",{x:2**18+tokyo.x,y:tokyo.y,z:18}).url,source("detail",tokyo).url);
assert.equal(source("color",{x:2**17,y:2**17,z:18}).id,"demgm_png");
for(const bounds of [{x:0,y:0,width:1000,height:1000},{x:995,y:350,width:10,height:20},{x:-2,y:350,width:5,height:5},{x:888.1,y:393.1,width:.04,height:.03}]) {
 const layout=plan(bounds,100000000);assert.ok(layout.tiles.length<=64);assert.ok(layout.right-layout.x<=16);assert.ok(layout.bottom-layout.y<=16);
 assert.ok(layout.box.x<=bounds.x);assert.ok(layout.box.x+layout.box.width>=bounds.x+bounds.width-1e-8);
 assert.ok(layout.box.y<=bounds.y&&layout.box.y+layout.box.height>=bounds.y+bounds.height-1e-8);
}
assert.equal(plan({x:0,y:1001,width:1000,height:10},1000).tiles.length,0);
assert.equal(elevation(0,39,16),100);assert.equal(elevation(255,216,240),-100);assert.equal(elevation(128,0,0),null);
assert.equal(elevationColor(null),null);assert.notDeepEqual(Array.from(elevationColor(0)),Array.from(elevationColor(2000)));
(async()=>{
 const atlases=[],messages=[],maps=new Maps((key,atlas)=>atlases.push([key,atlas]),m=>messages.push(m));
 const old=maps.update({x:0,y:0,width:1000,height:1000},1000,{baseMap:"detail",terrain:null});
 const recent=maps.update({x:888.1,y:393.1,width:.01,height:.01},2**25,{baseMap:"photo",terrain:null});
 assert.ok(maps.active<=8);
 for(let round=0;round<20;round++){for(const img of pending.splice(0))img.onload();await new Promise(r=>setImmediate(r));}
 await Promise.all([old,recent]);assert.equal(atlases.filter(([,a])=>a).length,1,"obsolete viewport must never replace the recent atlas");
 assert.ok(atlases.find(([,a])=>a)[1].sources.includes("seamlessphoto"));
 const before=pending.length;await maps.update({x:0,y:0,width:1000,height:1000},1000,{baseMap:null,terrain:null});
 assert.equal(pending.length,before);assert.equal(messages.at(-1),"");
 assert.equal(atlases.at(-1)[1],null);console.log("CONTEXT_TILES_BOUNDS_COVERAGE_ELEVATION_STALE_RESPONSES_OK");
})().catch(error=>{console.error(error);process.exitCode=1;});
'''
    subprocess.run(["node", "-e", program, str(ROOT)], check=True)


def verify_globe_math() -> None:
    """Check actual globe helpers, spherical clipping, raster fallback and gestures."""
    program = r'''
const assert = require("node:assert/strict"), fs = require("node:fs"), vm = require("node:vm");
const root = process.argv[1];
const sandbox = {window:{}, console, Math, Map, Float32Array, Uint8Array};
vm.createContext(sandbox);
for (const file of ["vendor/d3-array-3.2.4.min.js", "vendor/d3-geo-3.1.1.min.js", "globe.js"])
  vm.runInContext(fs.readFileSync(root + "/" + file, "utf8"), sandbox);
const Globe = sandbox.window.PlantGlobe;
const {globeForward:forward, globeInverse:inverse, globeCenterForAnchor:anchor} = Globe.coordinates;
const close = (a,b) => assert.ok(Math.abs(a-b)<1e-7, a+" != "+b);
const sky = Globe.space, scene = sky.scene();
assert.equal(JSON.stringify(scene), JSON.stringify(sky.scene()), "sky must not flicker or regenerate on rotation");
const star = {longitude:20,latitude:10};
const start = sky.point(star,800,600,0,0), moved = sky.point(star,800,600,35,20);
assert.ok(start && moved && Math.hypot(start[0]-moved[0],start[1]-moved[1])>100, "sky must follow the globe camera");
const wrapped = sky.point(star,800,600,360,0);
close(start[0],wrapped[0]); close(start[1],wrapped[1]);
assert.equal(sky.point({longitude:180,latitude:0},800,600,0,0),null,"clip far-side stars");
const segments=[], arcs=[];
const ctx={createRadialGradient(){return {addColorStop(){}};},fillRect(){},save(){},restore(){},translate(){},rotate(){},scale(){},
  beginPath(){},moveTo(...p){segments.push([p]);},lineTo(...p){segments.at(-1).push(p);},stroke(){},arc(...p){arcs.push(p);},fill(){}};
const frame={width:800,height:600,longitude:0,latitude:0,zoom:1};
sky.draw(ctx,frame,{stars:[star],constellations:[{points:[star,{longitude:180,latitude:0}],edges:[[0,1]]}]});
assert.equal(segments.length,0,"a constellation edge must not span the celestial horizon");
const pointAtZoom1=arcs[0].slice(0,2); arcs.length=0;
sky.draw(ctx,{...frame,zoom:4},{stars:[star],constellations:[]});
assert.deepEqual(arcs[0].slice(0,2),pointAtZoom1,"Earth zoom must not magnify the distant stars");
assert.equal(ctx.globalAlpha,1,"sky alpha must not leak into the climate map");
assert.equal(forward(180,0,100,0,0), null);
assert.equal(inverse(100.01,0,100,0,0), null);
close(inverse(0,0,100,179,90)[1],90);
for (const center of [[0,0],[146,34],[179,-25],[-179,70],[0,-90]]) {
  const projection = sandbox.d3.geoOrthographic().translate([0,0]).scale(100).rotate([-center[0],-center[1]]);
  for (const coordinate of [center,[0,0],[139.76,35.68],[151,-34],[-179,45],[179,-45]]) {
    const point = forward(...coordinate,100,...center);
    if (!point) continue;
    const expected = projection(coordinate); close(point[0],expected[0]); close(point[1],expected[1]);
    const restored = inverse(...point,100,...center);
    if (Math.abs(coordinate[1])<89.999 && Math.hypot(...point)<99.999) {
      close(((restored[0]-coordinate[0]+540)%360)-180,0); close(restored[1],coordinate[1]);
    }
  }
}
for (const camera of [[146,34],[179,-25],[0,75]]) {
  const coordinate = inverse(20,-15,100,...camera);
  const centered = anchor(coordinate,20,-15,200,camera[1]);
  assert.ok(centered); const point = forward(...coordinate,200,...centered);
  close(point[0],20); close(point[1],-15);
}
assert.equal(anchor([0,0],200,0,100,0),null);
const projection = sandbox.d3.geoOrthographic().translate([0,0]).scale(100).rotate([0,0]).clipAngle(90);
const path = sandbox.d3.geoPath(projection);
assert.equal(path({type:"LineString",coordinates:[[170,0],[175,5]]}),null);
const horizon = path({type:"LineString",coordinates:[[80,0],[100,0]]});
assert.ok(horizon && !/NaN|Infinity/.test(horizon));
const image = (rgba) => ({width:2,height:2,data:Uint8Array.from([...rgba,...rgba,...rgba,...rgba])});
const fallback = Object.create(Globe.prototype);
fallback.options = {width:4,height:4,zoom:1,longitude:0,latitude:0,opacity:.5,weatherVisible:true,climateVisible:false};
fallback.cpu = {createImageData:(w,h)=>({data:new Uint8ClampedArray(w*h*4)}),putImageData:(p)=>{fallback.output=p.data;}};
let textures = {world:image([200,40,20,255])}; fallback.pixels=(key)=>textures[key]||null;
fallback.renderCPU(4,4,1); assert.equal(fallback.output[23],128); assert.equal(fallback.output[20],200);
fallback.options.weatherVisible=false; fallback.renderCPU(4,4,1); assert.ok(fallback.output.every(v=>v===0));
fallback.options.weatherVisible=true; textures.mask=image([248,250,248,255]);
fallback.renderCPU(4,4,1); assert.ok(fallback.output.every(v=>v===0),"Japan missing cells erase NASA weather without white paint");
textures.baseMap=image([100,100,100,255]);fallback.options.baseMapOpacity=1;
fallback.renderCPU(4,4,1);assert.deepEqual(Array.from(fallback.output.slice(20,24)),[100,100,100,255]);
textures.japan=image([20,200,40,255]); fallback.renderCPU(4,4,1);
assert.deepEqual(Array.from(fallback.output.slice(20,24)),[60,150,70,255]);
fallback.options.opacity=0;fallback.renderCPU(4,4,1);
assert.deepEqual(Array.from(fallback.output.slice(20,24)),[100,100,100,255]);
fallback.options.baseMapOpacity=0;fallback.renderCPU(4,4,1);assert.ok(fallback.output.every(v=>v===0));
textures.terrain=image([20,40,60,255]);fallback.options.terrainOpacity=.5;
fallback.renderCPU(4,4,1);assert.deepEqual(Array.from(fallback.output.slice(20,24)),[20,40,60,128]);
fallback.options.baseMapOpacity=1;fallback.options.baseMapBox={x:950,y:0,width:100,height:1000};
fallback.options.terrainOpacity=0;fallback.options.longitude=-179;fallback.options.zoom=100;
fallback.renderCPU(4,4,1);assert.deepEqual(Array.from(fallback.output.slice(20,24)),[100,100,100,255],"atlas crosses the antimeridian");
fallback.options.latitude=90; fallback.options.zoom=10000; fallback.renderCPU(4,4,1);
assert.ok(fallback.output.every(v=>v===0),"polar cap must not sample Mercator edge values");
// Exercise actual pointer handlers with a DOM-sized map and two distinct pointer IDs.
const app=fs.readFileSync(root+"/app.js","utf8");
const names=["clamp","beginDrag","moveDrag","endDrag","rotateFromDrag"];
const functions=names.map(name=>app.match(new RegExp("^  function "+name+"\\([\\s\\S]*?^  }","m"))[0]).join("\n");
const state={projection:"globe",zoom:1,centerX:500,centerY:500,globeLongitude:146,globeLatitude:34,pointers:new Map(),pinch:null,drag:null};
const map={getBoundingClientRect:()=>({width:400,height:600,left:0,top:0}),getScreenCTM:()=>({a:1,d:1}),
  setPointerCapture:()=>{},hasPointerCapture:()=>true,releasePointerCapture:()=>{},classList:{add:()=>{},remove:()=>{}}};
let views=0,taps=0;
const setView=(zoom,x,y)=>{state.zoom=zoom;if(x!==undefined){state.centerX=x;state.centerY=y;}views++;};
const globe={invert:(x,y)=>inverse(x-200,y-300,184,...[state.globeLongitude,state.globeLatitude])};
const api=new Function("state","elements","globe","PlantGlobe","setView","selectFromEvent","MAP_SIZE",
  functions+"\nreturn {"+names.join(",")+"};")(state,{map},globe,Globe,setView,()=>taps++,1000);
const event=(id,x,y)=>({pointerId:id,button:0,clientX:x,clientY:y});
api.beginDrag(event(1,150,300));api.beginDrag(event(2,250,300));api.moveDrag(event(2,350,300));
assert.equal(state.zoom,2);assert.ok(views>0);assert.equal(state.pointers.size,2);
api.endDrag(event(2,350,300));assert.ok(state.drag&&state.drag.moved);assert.equal(state.pinch,null);
api.moveDrag(event(1,160,310));api.endDrag(event(1,160,310));assert.equal(taps,0);assert.equal(state.pointers.size,0);
state.projection="flat";state.zoom=1;api.beginDrag(event(3,150,300));api.beginDrag(event(4,250,300));
api.moveDrag(event(4,350,300));assert.equal(state.zoom,2);close(state.centerX,437.5);
console.log("GLOBE_COORDINATES_CLIPPING_FALLBACK_GESTURES_SPACE_ROTATION_OK");
'''
    subprocess.run(["node", "-e", program, str(ROOT)], check=True)


def verify_geography() -> None:
    """Exercise shared-edge removal and label clipping against the actual renderer."""
    program = r'''
const assert = require("node:assert/strict"), fs = require("node:fs"), vm = require("node:vm");
const root = process.argv[1];
const makeNode = (name) => ({name, attrs:{}, children:[], setAttribute(k,v){this.attrs[k]=v;},getAttribute(k){return this.attrs[k]??null;},
  append(...items){for(const item of items) this.children.push(...(item.name==="fragment"?item.children:[item]));},
  replaceChildren(...items){this.children=[];this.append(...items);},
  getContext(){return {measureText:(text)=>({width:text.length*11})};}});
const sandbox = {window:{}, console, Math, Map, Set, document:{
  createElementNS:(ns,name)=>makeNode(name), createDocumentFragment:()=>makeNode("fragment"), createElement:makeNode}};
vm.createContext(sandbox);
for(const file of ["vendor/d3-array-3.2.4.min.js","vendor/d3-geo-3.1.1.min.js","geography.js"])
  vm.runInContext(fs.readFileSync(root+"/"+file,"utf8"),sandbox);
const api=sandbox.window.PlantGeography;
const polygon=(coordinates)=>({geometry:{type:"Polygon",coordinates:[coordinates]}});
const joined=api.outsideBoundary([polygon([[0,0],[1,0],[1,1],[0,1],[0,0]]),polygon([[1,0],[2,0],[2,1],[1,1],[1,0]])]);
const edges=joined.coordinates.flatMap(r=>r.slice(1).map((p,i)=>[r[i],p]));
assert.equal(edges.length,6);
assert.ok(!edges.some(([a,b])=>a[0]===1&&b[0]===1),"interior country edge must be removed");
const islands=api.outsideBoundary([polygon([[0,0],[1,0],[1,1],[0,1],[0,0]]),polygon([[4,0],[5,0],[5,1],[4,1],[4,0]])]);
assert.equal(islands.coordinates.length,2,"disconnected islands must keep separate outlines");
const world=JSON.parse(fs.readFileSync(root+"/data/world-50m.geojson"));
const metadata=JSON.parse(fs.readFileSync(root+"/data/geography.json"));
assert.deepEqual(Object.keys(metadata.countries).sort(),world.features.map(f=>f.properties.code).sort());
assert.ok(metadata.regions.every(r=>/^#[0-9a-f]{6}$/.test(r.color)&&r.point.every(Number.isFinite)));
const data=api.prepare(world.features,world.places,metadata);
assert.equal(data.countries.length,242);assert.equal(data.capitals.length,200);
assert.deepEqual(data.regions.find(r=>r.id==="south-africa").members.map(m=>m.code).sort().join(","),"BWA,LSO,NAM,SWZ,ZAF");
assert.equal(data.capitals.filter(c=>c.code==="ZAF").length,3);
assert.ok(data.capitals.some(c=>c.code==="JPN"&&c.name==="東京"));
const layer=makeNode("g"), point=()=>[[100,100]], sample={regions:[],countries:[{name:"日本",point:[139,36]}],capitals:[]};
api.drawLabels(layer,sample,{width:200,height:200,zoom:1,point,visible:{countries:true}});
assert.equal(layer.children.filter(n=>n.attrs.class==="geography-label country-label").length,1);
api.drawLabels(layer,sample,{width:200,height:200,zoom:1,point,visible:{countries:false}});
assert.equal(layer.children.length,1);assert.equal(layer.children[0].children.length,0);
api.drawLabels(layer,sample,{width:200,height:200,zoom:1,point:()=>[[188,100]],disk:{x:100,y:100,radius:90},visible:{countries:true}});
assert.equal(layer.children.length,1,"omit text that cannot fit inside the globe limb");
api.drawLabels(layer,sample,{width:200,height:200,zoom:1,point:()=>[],visible:{countries:true}});
assert.equal(layer.children.length,1,"far hemisphere labels must be absent");
api.drawLabels(layer,{countries:[],capitals:[],regions:[{id:"east-asia",name:"東アジア",color:"#2b619d",point:[112,39],members:[]}]},
  {width:200,height:200,zoom:32,point:()=>[],centerRegion:"east-asia",visible:{regions:true}});
assert.equal(layer.children.length,2,"keep the central region labelled when zoomed past its label anchor");
const verifyBoxes=()=>{
  const labels=layer.children.filter(n=>String(n.attrs.class).includes("geography-label"));
  const boxes=labels.map(n=>n.attrs["data-box"].split(",").map(Number));
  for(let i=0;i<boxes.length;i++)for(let j=i+1;j<boxes.length;j++){
    const a=boxes[i],b=boxes[j];
    assert.ok(!(a[0]<b[2]&&a[2]>b[0]&&a[1]<b[3]&&a[3]>b[1]),"labels must not overlap");
  }
  assert.ok(labels.every(n=>n.children.every(child=>child.name!=="line")),"never add remote label callouts");
  return labels;
};
const coincident={countries:[{name:"中華人民共和国",code:"CHN",point:[116,40]}],
  capitals:[{name:"北京市",code:"CHN",point:[116,40]}],
  regions:[{id:"east-asia",name:"東アジア",color:"#2b619d",point:[116,40],members:[]}]};
api.drawLabels(layer,coincident,{width:640,height:480,point:()=>[[320,240]],centerCountry:"CHN",centerRegion:"east-asia",
  visible:{countries:true,capitals:true,regions:true}});
assert.equal(verifyBoxes().length,3,"keep country, region and capital at a coincident anchor");
api.drawLabels(layer,coincident,{width:640,height:480,zoom:16,point:()=>[[320,240]],
  visible:{countries:true,capitals:true,regions:true}});
assert.equal(verifyBoxes().length,3,"a region must not replace its country even without a central country hint");
const dense={countries:Array.from({length:50},(_,i)=>({name:"密集した国"+i,code:"D"+i,point:[0,0]})),capitals:[],regions:[]};
for(const zoom of [1,16,1]){
  api.drawLabels(layer,dense,{width:640,height:480,zoom,point:()=>[[320,240]],visible:{countries:true}});
  assert.ok(verifyBoxes().length<=3,"thin crowded names at every zoom rather than filling empty space");
}
const camera=[116.4,39.9];
for(const mode of ["flat","globe"])for(const zoom of [1,4,16,64,16,4,1]){
  const projection=mode==="flat"?sandbox.d3.geoMercator().center(camera).translate([320,240]).scale(480/(2*Math.PI)*zoom)
    :sandbox.d3.geoOrthographic().rotate([-camera[0],-camera[1]]).translate([320,240]).scale(480*.46*zoom).clipAngle(90);
  projection.clipExtent([[0,0],[640,480]]);
  const point=(lon,lat)=>mode==="globe"&&sandbox.d3.geoDistance(camera,[lon,lat])>Math.PI/2?[]:[projection([lon,lat])];
  api.drawLabels(layer,data,{width:640,height:480,zoom,point,projections:[projection],centerCountry:"CHN",centerRegion:"east-asia",
    disk:mode==="globe"?{x:320,y:240,radius:480*.46*zoom}:null,visible:{countries:true,capitals:true,regions:true}});
  const labels=verifyBoxes();
  if(zoom>=4){
    assert.ok(labels.some(n=>n.attrs.class==="geography-label country-label"&&n.attrs["data-code"]==="CHN"),mode+" China must survive regional zoom "+zoom);
    assert.ok(labels.some(n=>n.attrs.class==="geography-label region-label"&&n.attrs["data-code"]==="east-asia"),mode+" East Asia must survive regional zoom "+zoom);
    assert.ok(labels.some(n=>n.attrs.class==="geography-label capital-label"&&n.attrs["data-code"]==="CHN"),mode+" Beijing must survive regional zoom "+zoom);
  }else assert.ok(labels.length<Number(layer.attrs["data-visible-labels"]),"thin dense names in the whole-world view");
  if(mode==="globe")assert.ok(!labels.some(n=>n.attrs["data-code"]==="BRA"),"do not show the opposite hemisphere");
}
console.log("GEOGRAPHY_BOUNDARIES_CAPITALS_LABEL_CLIPPING_OK");
'''
    subprocess.run(["node", "-e", program, str(ROOT)], check=True)


def verify_comparison_math() -> None:
    """Exercise the actual pure helpers without a browser or network fixtures."""
    program = r'''
const assert = require("node:assert/strict");
const app = require("node:fs").readFileSync(process.argv[1], "utf8");
const names = ["boundedChartWindow", "validNumber", "calendarDays", "dataSeries",
  "averageByCalendarDay", "sameCell", "chartLocationGroups", "chartSeriesStyle",
  "oppositeHemispheres", "shiftedDailyValues", "shiftedMonthIndex", "normalizePlantSearch", "plantMatchesCategory"];
const functions = names.map(name => {
  const match = app.match(new RegExp("^  function " + name + "\\([\\s\\S]*?^  }", "m"));
  assert.ok(match, name + " missing");
  return match[0];
}).join("\n");
const state = { currentRecord: {cell:{latitude:36,longitude:139.375},location:{headerLabel:"B"}} };
const api = new Function("state", "FILL_VALUE", functions + "\nreturn {" + names.join(",") + "};")(state, -999);
assert.deepEqual(api.boundedChartWindow(-20, 10), {start:0,end:30});
assert.deepEqual(api.boundedChartWindow(355, 385), {start:335,end:365});
assert.deepEqual(api.boundedChartWindow(100, 101), {start:100,end:106});
assert.deepEqual(api.boundedChartWindow(0, 999), {start:0,end:365});
assert.equal(api.calendarDays().length, 366);
assert.equal(api.calendarDays()[59], "0229");
assert.equal(api.normalizePlantSearch("さんすべりあ"), api.normalizePlantSearch("サンスベリア"));
assert.equal(api.normalizePlantSearch("Ｆｉｃｕｓ・Elastica"), api.normalizePlantSearch("ficus elastica"));
const sharedPlant = {category:"perennials",additionalCategories:["bulbs"]};
assert.equal(api.plantMatchesCategory(sharedPlant, "all"), true);
assert.equal(api.plantMatchesCategory(sharedPlant, "perennials"), true);
assert.equal(api.plantMatchesCategory(sharedPlant, "bulbs"), true);
assert.equal(api.plantMatchesCategory(sharedPlant, "annuals"), false);
assert.equal(api.plantMatchesCategory({category:"perennials"}, "bulbs"), false);
const numberedDays = Array.from({length:366}, (_, index) => index);
assert.equal(api.shiftedDailyValues(numberedDays)[0], 183);
assert.equal(api.shiftedDailyValues(numberedDays)[183], 0);
assert.equal(api.shiftedDailyValues(numberedDays)[365], 182);
assert.equal(api.shiftedMonthIndex(0), 6);
assert.equal(api.shiftedMonthIndex(6), 0);
assert.equal(api.oppositeHemispheres({cell:{latitude:35}}, {cell:{latitude:-18}}), true);
assert.equal(api.oppositeHemispheres({cell:{latitude:35}}, {cell:{latitude:18}}), false);
const series = api.averageByCalendarDay({properties:{parameter:{T:{"19910101":0,"19920101":2,"19910102":-999,"19920229":8}}}}, "T");
assert.equal(series[0].value, 1);
assert.equal(series[0].count, 2);
assert.equal(series[1].value, -999);
assert.equal(series[59].value, 8);
assert.equal(api.validNumber(0), true);
assert.equal(api.validNumber(null), false);
assert.equal(api.validNumber(NaN), false);
assert.equal(api.chartLocationGroups(false)[0].role, "選択地点 A");
assert.equal(api.chartLocationGroups(false)[0].colors[0], "#2463b4");
assert.equal(api.chartSeriesStyle("temperature", api.chartLocationGroups(false)[0], 0).outlined, false);
assert.equal(api.chartSeriesStyle("temperature", api.chartLocationGroups(false)[0], 1).color, "#227bb9");
state.referenceRecord = {...state.currentRecord};
assert.equal(api.chartLocationGroups(false)[0].role, "基準 A");
assert.equal(api.chartLocationGroups(false)[0].colors[0], "#2463b4");
state.currentRecord = {cell:{latitude:28,longitude:113.125},location:{headerLabel:"B2"}};
const groups = api.chartLocationGroups(true);
assert.deepEqual(groups.map(g => g.role), ["基準 A", "比較 B"]);
assert.equal(groups[0].name, "B");
assert.equal(groups[1].name, "B2");
assert.equal(api.chartLocationGroups(false)[0].role, "比較 B");
for (const group of groups) {
  assert.deepEqual(api.chartSeriesStyle("temperature", group, 0), {color:"#d84a36",outlined:group.isBaseline});
  assert.deepEqual(api.chartSeriesStyle("temperature", group, 1), {color:"#227bb9",outlined:group.isBaseline});
  assert.equal(api.chartSeriesStyle("solar", group, 0).color, group.colors[0]);
  assert.equal(api.chartSeriesStyle("humidity", group, 0).outlined, false);
}
state.currentRecord = state.referenceRecord;
assert.equal(api.chartSeriesStyle("temperature", api.chartLocationGroups(false)[0], 1).outlined, true);
console.log("COMPARISON_MATH_OK");
'''
    subprocess.run(["node", "-e", program, str(ROOT / "app.js")], check=True)


def verify_place_search() -> None:
    index = json.loads((ROOT / "data/place-search-index.json").read_text())
    japan = index["japan"]
    world = []
    for filename in index["worldFiles"]:
        world.extend(json.loads((ROOT / "data" / filename).read_text()))
    require(len(world) == index["worldCount"], "place search count mismatch")
    require(len(japan) >= 1700 and len(world) >= 180000, "incomplete place search sources")
    rows = japan + world
    require(len({row[0] for row in rows}) == len(rows), "duplicate place ID")
    require(all(len(row) == 6 and row[1] and row[2] and isinstance(row[5], str)
                and -85.05 <= row[3] <= 85.05 and -180 <= row[4] <= 180
                for row in rows), "invalid place search record")
    require(any(row[0] == "jp-131016" and row[2] == "東京都千代田区" and 35.6 < row[3] < 35.8
                and 139.7 < row[4] < 139.8 for row in japan), "Chiyoda ward is missing")
    require(any(row[0] == 2643743 and "ロンドン" in row[5].split(",") for row in world),
            "world place alternate name is missing")


def verify_plant_catalog(app: str) -> None:
    catalog = load_plant_catalog(ROOT)
    outlines = json.loads((ROOT / 'data/plant-outlines.json').read_text())
    for filename in catalog['outlineFiles'][1:]:
        chunk = json.loads((ROOT / 'data' / filename).read_text())
        require(chunk['schema'] == outlines['schema']
                and chunk['sourceSha256'] == outlines['sourceSha256']
                and chunk['simplificationDegrees'] == outlines['simplificationDegrees'],
                'outline source or drawing precision mismatch')
        require(not (set(outlines['plantKeys']) & set(chunk['plantKeys']))
                and not (set(outlines['outlines']) & set(chunk['outlines'])),
                'outline chunks must not override another chunk')
        require((ROOT / 'data' / filename).stat().st_size <= 3 * 1024 * 1024, 'outline chunk too large')
        outlines['plantKeys'].update(chunk['plantKeys'])
        outlines['outlines'].update(chunk['outlines'])
    plants = catalog['plants']
    representatives = catalog['representativeLocations']
    require(set(representatives) <= {p['id'] for p in plants if p['originKind'] == 'native'}
            and set(representatives) <= set(outlines['plantKeys']), "plant representative has no native range")
    require('monstera-deliciosa' in representatives, "Monstera representative is missing")
    require(all(-85.05 <= point['latitude'] <= 85.05 and -180 <= point['longitude'] <= 180
                and isinstance(point['occurrenceKey'], int) and point['occurrenceKey'] > 0
                and re.fullmatch(r'[A-Z]{2}', point['countryCode'])
                and re.fullmatch(r'[0-9a-f-]{36}', point['datasetKey'])
                for point in representatives.values()), "invalid plant representative")
    regional_points = catalog['regionalRepresentativeLocations']
    expected_ranges = {'-'.join(plant['regionCodes']) for plant in plants if plant['regionCodes']}
    require(set(regional_points) == expected_ranges, "a catalogued plant distribution is missing a regional point")
    require(all(point['regionCode'] in region.split('-')
                and -85 <= point['latitude'] <= 85 and -180 <= point['longitude'] <= 180
                for region, point in regional_points.items()), "invalid regional representative coordinates or source")
    require(catalog['schema'] == outlines['schema'] == 1, 'plant schema mismatch')
    require(catalog['regionSource']['sha256'] == outlines['sourceSha256'], 'plant boundary source mismatch')
    require(catalog['ratingMethod']['kind'] == 'editorial-provisional', 'rating method missing')
    expected = {'tropical','vegetables','annuals','perennials','trees','australian','succulents','caudex','tillandsia','bulbs','fruits','herbs','orchids','ferns','aquatic','carnivorous','bonsai'}
    require(catalog['checkedAt'] == '2026-10-27', 'catalog update date missing')
    require(len(plants) >= 10000 and len({p['id'] for p in plants}) == len(plants), 'plant count or duplicate ID')
    require({c['id'] for c in catalog['categories']} == expected, 'plant categories mismatch')
    pickup_groups = json.loads(app.split('const PLANT_PICKUP_GROUPS = ', 1)[1].split(';', 1)[0])
    pickup_ids = [plant_id for entries in pickup_groups.values() for plant_id, label in entries]
    pickup_labels = [label for entries in pickup_groups.values() for _, label in entries]
    require(set(pickup_groups) == expected and all(pickup_groups.values()), 'pickup genre mismatch')
    require(len(pickup_ids) == len(set(pickup_ids)) == len(set(pickup_labels)) == 200
            and all(label.strip() for label in pickup_labels), 'pickup count, ID or label mismatch')
    require(catalog['categories'][0]['id'] == 'tropical', 'plant genres must start with houseplants')
    require(set(pickup_ids) <= {p['id'] for p in plants if p['reference']['stars'] >= 3
                               and p['id'] in outlines['plantKeys']}, 'pickup plant lacks catalog or range data')
    styles = (ROOT / 'styles.css').read_text(encoding='utf-8')
    require(set(re.findall(r'\.plant-result\[data-category="([^"]+)"\] \{ --plant-category-color:', styles))
            == expected, 'pickup and catalog genres must have background colors')
    optional = {'name','aliases','additionalCategories','marketEvidence'}
    # The initial catalog lost 13 distinct publication entries in the catalog audit.
    original_size = 4987
    protected = [{k:v for k,v in p.items() if k not in optional} for p in plants[:original_size]]
    scilla = next(p for p in protected if p['id'] == 'othocallis-mischtschenkoana')
    require((scilla['scientificName'], scilla['taxonAuthor'], scilla['sourceUrl']) == (
        'Scilla mischtschenkoana', 'Grossh.', 'https://powo.science.kew.org/taxon/urn:lsid:ipni.org:names:540920-1'
    ), 'Scilla accepted name and source must agree')
    scilla.update(scientificName='Othocallis mischtschenkoana', taxonAuthor='(Grossh.) Speta',
                  sourceUrl='https://powo.science.kew.org/taxon/urn:lsid:ipni.org:names:1003482-1')
    require(hashlib.sha256(json.dumps(protected, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
            == '768e5d0e227aae5d28ff8e972433b3bd18fda6b6fa698564b67ce1f3d026b2d3',
            'remaining original IDs, order, taxonomy, distribution, ratings and notes must remain unchanged')
    native = [p for p in plants if p['originKind'] != 'unresolved']
    require(len({p['scientificName'] for p in native}) == len(native), 'duplicate accepted botanical taxa')
    require(catalog['plantCount'] == len(plants) and catalog['plantFiles'], 'record chunks or catalog count missing')
    market_sources = ('https://www.engei.net/products/detail?', 'https://shop.takii.co.jp/products/detail/',
        'https://www.youran.biz/shopdetail/', 'https://www.y-bonsai.co.jp/shopdetail/',
        'https://e-mizukusa.com/', 'https://www.akb.jp/c/', 'https://touhou-en.ocnk.net/product/',
        'https://www.baranoie.com/shopdetail/', 'https://koketane.base.shop/items/',
        'https://yoshunen.shop-pro.jp/', 'https://sakata-netshop.com/shop/g/',
        'https://store.shopping.yahoo.co.jp/hiros-pitcherplants/',
        'https://green-rocket.jp/item/', 'https://green-netbox.com/pe-zi/syouhin/',
        'https://www.kokkaen-ec.jp/products/detail/', 'https://www.greendego.jp/SHOP/',
        'https://greensnap.co.jp/', 'https://www.hanahiroba.com/c/',
        'https://item.rakuten.co.jp/peteco-thegarden/', 'https://item.rakuten.co.jp/chanet3980/',
        'https://ofg-web-shop.com/?pid=')
    additions = plants[original_size:]
    require(all(p['checkedAt'] in ('2026-10-25','2026-10-26','2026-10-27') and p.get('marketEvidence')
                and all(e['url'].startswith(market_sources) and e['sourceLabel']
                        and e['checkedAt'] in ('2026-10-25','2026-10-26','2026-10-27') for e in p['marketEvidence'])
                for p in additions), 'new entries need directly linked retail identity evidence')
    require(all(p['taxonRank'] == 'market-name' or
                (p['originKind'] == 'native' and p['taxonRank'] in ('species','variety','subspecies')
                 and p['taxonomySource'] in ('POWO','WCVP') and p['regionCodes']
                 and p['reference']['basis'] == 'distribution' and p['reference']['stars'] in (3,4))
                for p in additions), 'new botanical taxa need independently confirmed native ranges')
    for p in additions:
        if p['originKind'] != 'native':
            continue
        query = p.get('retailTaxon', '')
        require(query, 'retail botanical identity missing')
        if ' var. ' in query or ' subsp. ' in query:
            require(p['taxonRank'] == ('variety' if ' var. ' in query else 'subspecies')
                    and query.split()[-1] == p['scientificName'].split()[-1],
                    'a synonymized colour form must not inherit a whole-species native range')
    market = [p for p in additions if p['taxonRank'] == 'market-name']
    # Seller titles belong in evidence, including when they contain packaging
    # details. Display names and search aliases must describe the plant.
    product_only = re.compile(
        r'曲がり樹形|かえるのお庭|オアシス苗|陶器マットブラック塗装鉢'
        r'|^オリジナルプランツポット|^ハイドロ(?:カルチャー用|苗\d+φ)'
        r'|^育苗用培地\s+オアシスホルティキューブ|^キッチンプランター専用受け皿'
        r'|^西濃運輸お届け$|^商品画像の花色をお届け$'
        r'|^ジフィーセブンC苗\s|^セル苗\s|^連結パック苗\s'
        r'|お徳用パック\)?$|\s\d+粒$|\d+日発送予定$'
        r'|^ポトス(?:\s+ヘゴ|\(斑入り\)\s+タワー)$'
    )
    product_labels = [(p['id'], label) for p in plants for label in (p['name'], *p['aliases'])
                      if product_only.search(unicodedata.normalize('NFKC', label))]
    require(not product_labels, f'product-only labels must not appear in plant names or aliases: {product_labels[:8]}')
    require(market and all(p['sourceUrl'].startswith(market_sources) and p['sourceLabel']
                and p['reference']['basis'] == 'market' for p in market), 'market-name provenance missing')
    wcvp = catalog['taxonomySources']['WCVP']
    require(wcvp['version'] == 16 and wcvp['extractedAt'] == '2026-06-04'
            and wcvp['license'] == 'CC BY 3.0'
            and wcvp['sha256'] == 'd32ea2b3a85e489b14e83bcc9eae7274532e1d113753f7be290d4b2dfde573fa',
            'official WCVP fallback snapshot provenance missing')
    require({p['id'] for p in plants if p['taxonRank'] == 'horticultural-group'}
            == {'garden-pansies', 'hybrid-hellebores', 'garden-strawberries', 'garden-lemons'},
            'garden group list differs from the reviewed catalog')
    for plant in plants:
        require(plant['taxonRank'] in ('species','variety','subspecies','cultivar','horticultural-group','market-name'), 'invalid taxon rank')
        require(plant['originKind'] in ('native','cultigen','unresolved'), 'invalid origin kind')
        require(plant['checkedAt'] in ('2026-10-27','2026-10-26','2026-10-25','2026-10-06','2026-09-26'), 'source check date missing')
        additional = plant.get('additionalCategories', [])
        require(isinstance(additional, list) and len(additional) == len(set(additional))
                and set(additional) <= set(expected) - {plant['category']}, 'invalid additional genre')
        require(plant['sourceUrl'].startswith(('https://powo.science.kew.org/taxon/', 'https://www.rhs.org.uk/plants/') + market_sources), 'plant source missing')
        rating = plant['reference']
        require(type(rating['stars']) is int and 1 <= rating['stars'] <= 5 and rating['reason'] and rating['sourceUrl'].startswith('https://'), 'plant rating lacks reason or source')
        if plant['originKind'] == 'unresolved':
            require((plant['id'] == 'philodendron-birkin' or plant['taxonRank'] in ('horticultural-group','market-name'))
                    and not plant['nativeAreas'] and not plant['regionCodes'] and plant['id'] not in outlines['plantKeys']
                    and rating['stars'] <= 2, 'unresolved origin must have low reference rating and no outline')
        else:
            require(len(plant['nativeAreas']) == len(plant['regionCodes']) and plant['regionCodes'] == sorted(set(plant['regionCodes'])), 'native region mapping incomplete')
            require(outlines['plantKeys'][plant['id']] == '-'.join(plant['regionCodes']), 'outline region mismatch')
    for outline in outlines['outlines'].values():
        require(outline['rings'], 'empty plant outline')
        for ring in outline['rings']:
            require(len(ring) >= 4 and ring[0] == ring[-1], 'open plant outline ring')
            require(all(len(pt) == 2 and -180.001 <= pt[0] <= 180.001 and -90 <= pt[1] <= 90 for pt in ring), 'invalid plant coordinates')
    by_id = {p['id']:p for p in plants}
    bulbs = {'Tulipa gesneriana', 'Narcissus pseudonarcissus', 'Narcissus tazetta',
             'Hyacinthus orientalis', 'Muscari armeniacum', 'Crocus vernus',
             'Freesia refracta', 'Ranunculus asiaticus', 'Anemone coronaria',
             'Cyclamen persicum', 'Dahlia pinnata', 'Gladiolus dalenii',
             'Hippeastrum vittatum', 'Zantedeschia aethiopica', 'Lycoris radiata',
             'Nerine bowdenii', 'Allium giganteum', 'Agapanthus praecox',
             'Lilium longiflorum', 'Lilium auratum'}
    species_tulips = {'Tulipa clusiana', 'Tulipa humilis', 'Tulipa tarda', 'Tulipa turkestanica',
                     'Tulipa saxatilis', 'Tulipa linifolia', 'Tulipa sylvestris', 'Tulipa kaufmanniana'}
    bulbs |= species_tulips
    require(bulbs <= {p['scientificName'] for p in plants if p['category'] == 'bulbs'},
            'selected bulb species missing')
    require(set(outlines['plantKeys']) == {p['id'] for p in plants if p['regionCodes']},
            'outline chunk membership mismatch')
    require(next(c['label'] for c in catalog['categories'] if c['id'] == 'bulbs') == '草花（球根植物）',
            'bulb genre label mismatch')
    require(by_id['liatris-spicata']['category'] == 'perennials'
            and 'bulbs' in by_id['liatris-spicata'].get('additionalCategories', []),
            'shared perennial/bulb membership missing')
    require(all(p['note'] and p['reference']['reason'] for p in plants if p['category'] == 'bulbs'),
            'bulb species or cultivar explanation missing')
    require(all(by_id[pid]['originKind'] == 'cultigen' for pid in ('tulipa-gesneriana', 'dahlia-pinnata')),
            'cultivated bulb origin must be distinguished from native range')
    require(all(p['originKind'] == 'native' and p['taxonRank'] == 'species'
                and '原種チューリップ' in p['aliases'] for p in plants if p['scientificName'] in species_tulips),
            'species tulips must retain native species scope and common search alias')
    require('Tulipa bakeri' in by_id['tulipa-saxatilis']['aliases']
            and 'Tulipa batalinii' in by_id['tulipa-linifolia']['aliases'],
            'familiar tulip synonym search missing')
    require(set(by_id['dracaena-trifasciata']['nativeAreas']) == {'Cameroon','Central African Republic','Congo','DR Congo','Equatorial Guinea','Gabon','Nigeria','Tanzania'}, 'Sansevieria native range changed')
    require(by_id['solanum-tuberosum']['reference']['stars'] == 1 and '長日' in by_id['solanum-tuberosum']['reference']['reason'], 'potato improvement note missing')
    require('フレンチマリーゴールド' in by_id['tagetes-erecta']['aliases'] and '別名' in by_id['tagetes-erecta']['note'], 'marigold synonym explanation missing')
    perennials = {'Echinacea purpurea', 'Rudbeckia fulgida', 'Oenothera lindheimeri',
                  'Achillea millefolium', 'Stachys byzantina', 'Phlox subulata',
                  'Gypsophila paniculata', 'Veronica spicata', 'Geranium sanguineum',
                  'Platycodon grandiflorus', 'Liatris spicata', 'Physostegia virginiana',
                  'Phlox paniculata', 'Monarda didyma', 'Helenium autumnale',
                  'Campanula persicifolia', 'Lamprocapnos spectabilis', 'Tricyrtis hirta',
                  'Farfugium japonicum', 'Paeonia lactiflora'}
    require(perennials <= {p['scientificName'] for p in plants if p['category'] == 'perennials'},
            'requested perennial species missing')
    require('夏' in by_id['lamprocapnos-spectabilis']['reference']['reason']
            and '休眠' in by_id['lamprocapnos-spectabilis']['reference']['reason'], 'summer dormancy explanation missing')
    trees = {'Camellia japonica', 'Camellia sasanqua', 'Gardenia jasminoides', 'Pieris japonica',
             'Nerium oleander', 'Kalmia latifolia', 'Hydrangea macrophylla', 'Enkianthus perulatus',
             'Spiraea thunbergii', 'Spiraea cantoniensis', 'Spiraea japonica', 'Kerria japonica',
             'Deutzia crenata', 'Cornus florida', 'Cornus kousa', 'Styrax japonicus',
             'Chimonanthus praecox', 'Cercis chinensis', 'Syringa vulgaris', 'Magnolia denudata'}
    require(trees <= {p['scientificName'] for p in plants if p['category'] == 'trees'},
            'requested flowering tree species missing')
    require('遅霜' in by_id['magnolia-denudata']['reference']['reason']
            and '改良' in by_id['syringa-vulgaris']['reference']['reason'], 'flowering/cultivar explanation missing')
    australian_research = {'Acacia baileyana', 'Eucalyptus gunnii', 'Melaleuca citrina',
        'Grevillea lanigera', 'Banksia ericifolia', 'Melaleuca linariifolia', 'Westringia fruticosa',
        'Eremophila nivea', 'Chamelaucium uncinatum', 'Boronia heterophylla', 'Hardenbergia violacea',
        'Actinotus helianthi', 'Anigozanthos flavidus', 'Leucophyta brownii', 'Crowea exalata',
        'Backhousia citriodora', 'Leptospermum petersonii', 'Erioseira myoporoides',
        'Ceratopetalum gummiferum', 'Telopea speciosissima'}
    succulent_research = {'Echeveria agavoides', 'Echeveria elegans', 'Echeveria laui', 'Echeveria lilacina',
        'Haworthia cooperi', 'Haworthia cymbiformis', 'Haworthia retusa', 'Haworthia truncata',
        'Haworthiopsis attenuata', 'Agave parryi', 'Agave victoriae-reginae', 'Agave potatorum',
        'Agave attenuata', 'Agave americana', 'Crassula ovata', 'Kalanchoe tomentosa',
        'Aeonium arboreum', 'Sempervivum tectorum', 'Sedum morganianum', 'Curio rowleyanus'}
    caudex_research = {'Pachypodium rosulatum subsp. gracilius', 'Pachypodium lamerei',
        'Pachypodium densiflorum', 'Pachypodium brevicaule', 'Pachypodium eburneum',
        'Adenium obesum', 'Operculicarya pachypus', 'Operculicarya decaryi', 'Fockea edulis',
        'Adenia glauca', 'Cyphostemma juttae', 'Dorstenia foetida', 'Jatropha podagrica',
        'Sinningia leucotricha', 'Dioscorea elephantipes', 'Othonna euphorbioides',
        'Othonna herrei', 'Tylecodon paniculatus', 'Tylecodon reticulatus', 'Pelargonium triste'}
    tillandsia_research = {f'Tillandsia {name}' for name in (
        'ionantha', 'xerographica', 'usneoides', 'caput-medusae', 'stricta', 'brachycaulos',
        'bulbosa', 'butzii', 'tectorum', 'juncea', 'streptophylla', 'harrisii', 'fuchsii',
        'magnusiana', 'tricolor', 'seleriana', 'capitata', 'aeranthos', 'bergeri', 'tenuifolia')}
    for category, requested in [('australian', australian_research), ('succulents', succulent_research),
                                ('caudex', caudex_research), ('tillandsia', tillandsia_research)]:
        group = [p for p in plants if p['category'] == category]
        require(requested <= {p['scientificName'] for p in group}, 'requested research species missing')
        require(all(p['note'] and p['reference']['reason'] for p in group if p['scientificName'] in requested),
                'individual research caveat missing')
    require('Philotheca myoporoides' in by_id['erioseira-myoporoides']['aliases'], 'revised name search alias missing')
    require(by_id['eremophila-nivea']['reference']['stars'] == 3
            and '接ぎ木' in by_id['eremophila-nivea']['note'], 'grafted plant limitation missing')
    require('変種' in by_id['haworthia-cooperi']['note']
            and '基本変種' in by_id['haworthia-cymbiformis']['note'], 'variety source scope missing')
    require(by_id['aeonium-arboreum']['originKind'] == 'native'
            and by_id['aeonium-arboreum']['taxonRank'] == 'species'
            and '黒法師' in by_id['aeonium-arboreum']['note']
            and '園芸品種' in by_id['aeonium-arboreum']['note'], 'Aeonium cultivar/species distinction missing')
    require(by_id['pachypodium-rosulatum-subsp-gracilius']['taxonRank'] == 'subspecies'
            and by_id['pachypodium-rosulatum']['taxonRank'] == 'species', 'Gracilius subspecies distinction missing')
    require(all('発根' in p['note'] and '自根' in p['note'] for p in plants
                if p['scientificName'] in caudex_research), 'rooted caudex comparison scope missing')
    require('休' in by_id['dioscorea-elephantipes']['reference']['reason']
            and '露出' in by_id['fockea-edulis']['reference']['reason'], 'caudex season/exposure explanation missing')
    require(all(p['taxonRank'] == 'species' and p['originKind'] == 'native'
                for p in plants if p['scientificName'] in tillandsia_research),
            'Tillandsia research must refer to original species')
    select_body = re.search(r'^  function selectPlant\([\s\S]*?^  }', app, re.M).group(0)
    require('setView(' not in select_body and 'focusPlantOrigin(' not in select_body, 'plant selection must preserve view')
    print(f'PLANT_CATALOG_OK {len(plants)} entries, {original_size} original records, 17 genres, retail evidence, market/native separation, outlines')


def main() -> None:
    require(hashlib.sha256((ROOT / 'vendor/d3-array-3.2.4.min.js').read_bytes()).hexdigest() == '80aa70d0cd17dabddf6d056494ea17926a45a69da8b7850220aace331bad671d', "projection vendor bytes changed")
    require(hashlib.sha256((ROOT / 'vendor/d3-array-LICENSE.txt').read_bytes()).hexdigest() == '3e6849627f74ff73c257a3ae1efb574015d94fc1035c05ec3c15805165efcbc4', "projection vendor bytes changed")
    require(hashlib.sha256((ROOT / 'vendor/d3-geo-3.1.1.min.js').read_bytes()).hexdigest() == '23e574f1e8d4716d622bce45356a379b66a277162b145f5f147e4c8daefb73d2', "projection vendor bytes changed")
    require(hashlib.sha256((ROOT / 'vendor/d3-geo-LICENSE.txt').read_bytes()).hexdigest() == '3e3edc1224eec9c39cd26491a21304a62883c1e5b6a65c5283ccc7a6cc94baee', "projection vendor bytes changed")
    require(PUBLIC_FILES == DEPLOY_FILES, 'public verifier file allowlist differs from deployment')
    verify_place_search()
    actual_files = {
        path.relative_to(ROOT).as_posix()
        for path in ROOT.rglob("*")
        if path.is_file()
        and ".git" not in path.relative_to(ROOT).parts
        and "_site" not in path.relative_to(ROOT).parts
        and "__pycache__" not in path.relative_to(ROOT).parts
    }
    require(actual_files == SOURCE_FILES, f"source file allowlist mismatch: {sorted(actual_files ^ SOURCE_FILES)}")

    index = (ROOT / "index.html").read_text(encoding="utf-8")
    app = (ROOT / "app.js").read_text(encoding="utf-8")
    styles = (ROOT / "styles.css").read_text(encoding="utf-8")
    workflow = (ROOT / ".github/workflows/pages.yml").read_text(encoding="utf-8")
    robots = (ROOT / "robots.txt").read_text(encoding="utf-8")
    sitemap = (ROOT / "sitemap.xml").read_text(encoding="utf-8")

    require("img-src 'self' data: https://cyberjapandata.gsi.go.jp;" in index, "GSI must be the only external image origin")
    require(all(f'id="{key}"' in index for key in ('baseMapMode','baseMapOpacity','terrainToggle','terrainStyle','terrainOpacity','mapAttribution')), "context-map controls missing")
    require('value="mono"' in index and 'type="range" min="0" max="100" value="100"' in index, "map controls defaults/range missing")
    require('id="worldWeatherMask"' in index and 'mask="url(#worldWeatherMask)"' in index, "Japan mask must erase weather rather than paint over context maps")
    require("Content-Security-Policy" in index, "CSP meta is missing")
    require("connect-src 'self' https://power.larc.nasa.gov" in index, "POWER must be the only external connection")
    require("'unsafe-inline'" not in index and "'unsafe-eval'" not in index, "unsafe CSP directive")
    require(re.search(r'<script src="\./app\.js\?v=[\w-]+" defer></script>', index), "versioned local deferred script missing")
    require('href="./styles.css?v=20261112-place-disclosure"' in index, "versioned local stylesheet missing")
    require(all(f'id="{key}"' in index for key in ('plantSearch','plantCategory','plantResults','plantOriginLayer','plantReferenceStars')), "plant search, categories, outline or ratings missing")
    require("地域全域の自生を示す線ではありません" in index, "native-region boundary caveat missing")
    require("耐寒性・栽培可否の判定ではありません" in index, "reference rating disclaimer missing")
    require(".plant-origin-outline" in styles and "stroke-width: 3.5" in styles, "native-country outline style missing")
    require(not re.search(r"<script[^>]+src=[\"']https?://", index), "external script detected")
    require(
        not re.search(r"<link[^>]+rel=[\"']stylesheet[\"'][^>]+href=[\"']https?://", index),
        "external stylesheet detected",
    )
    require("referrer\" content=\"no-referrer" in index, "no-referrer policy missing")
    require("Cookie、アクセス解析、現在地取得" in index, "privacy disclosure missing")
    require("通常の通信情報" in index and "NASA POWERへ送信" in index, "external transmission disclosure missing")
    require("1991–2020年の気候平均" in index, "independent climate-average label missing")
    require("公式の1km日別平年値ではありません" in index, "Japan estimate caveat missing")
    require("Webメルカトル" in index, "projection disclosure missing")
    require("<title id=\"mapTitle\">" not in index, "hover map tooltip must stay absent")
    require('aria-label="世界地図"' in index, "accessible map label missing")
    require(index.count('href="#worldLayer"') == 3, "three wrapped world copies are required")
    require('x="-1000"' in index and 'x="1000"' in index, "east-west world copies missing")
    require("0.5°×0.625°" in index and "1°×1°格子" in index, "native resolution disclosure missing")
    require("日本以外の気温・降水量・相対湿度は選択した枠に対応する元格子の空間平均" in index, "meteorology-grid disclosure missing")
    require("日射量は同じ中心点に対応する別の1°×1°格子" in index, "solar-grid distinction missing")
    require("通常日は30年分、2月29日は8年分" in index, "daily aggregation sample disclosure missing")
    require("月降水量" in index and "mm/月" in index and "年降水量" in index, "precipitation total labels missing")
    require("日平均量に各月・年の日数を掛けて" in index, "precipitation conversion disclosure missing")
    require("使い方" not in index, "guide link must stay absent until its note exists")
    for url in (
        "https://naturewxlab.com/",
        "https://www.youtube.com/@nature_wx_lab",
        "https://note.com/nature_wx_lab",
        "https://x.com/nature_wx_lab",
    ):
        require(f'href="{url}"' in index, f"header link missing: {url}")
    require('id="resultPanel"' in index and 'aria-controls="resultPanel"' in index, "floating data panel missing")
    require('id="resultPanel" class="result-panel" aria-labelledby="resultHeading" hidden' in index, "floating panel must be hidden initially")
    require(index.count("data-result-resize") == 4, "four floating-panel resize handles are required")
    require('role="tablist"' in index and index.count("data-result-tab=") == 6, "six result-panel tabs are required")
    require(index.count("data-result-page=") == 6, "six result-panel pages are required")
    for control_id in ("setReference", "toggleComparison", "referenceShortLabel", "clearReference",
                       "swapLocations", "resetLocations", "resetMapLocations", "referenceLocation", "currentLocation"):
        require(f'id="{control_id}"' in index, f"comparison control missing: {control_id}")
    for result_page in ("overview", "temperature", "precipitation", "solar", "humidity", "monthly"):
        require(f'data-result-tab="{result_page}"' in index, f"result tab missing: {result_page}")
        require(f'data-result-page="{result_page}"' in index, f"result page missing: {result_page}")
    require('id="layerPanel" class="layer-panel"' in index, "left map-layer panel missing")
    require(index.count('data-weather-layer=') == 4, "four weather-layer controls are required")
    period_select = re.search(r'<select id="layerPeriod">([\s\S]*?)</select>', index)
    require(period_select is not None and period_select.group(1).count('<option value=') == 13, "annual and monthly period selector missing")
    require('id="weatherLayerToggle"' in index and 'id="weatherLayerOpacity"' in index, "weather-layer display controls missing")
    require('id="weatherLayer"' in index and 'id="weatherImage"' in index, "weather raster layer missing")
    require("日本の気温・降水・日射・湿度は約1kmの独自推定" in index, "map-layer provenance missing")
    require("日本のメッシュをクリックしてもNASA POWERへは接続しません" in index, "Japan privacy disclosure missing")
    require('id="japanImage"' in index and 'id="japanOcclusion"' in index, "Japan map overlay missing")
    for chart_id in ("temperatureChart", "precipitationChart", "solarChart", "humidityChart"):
        require(f'id="{chart_id}"' in index, f"chart missing: {chart_id}")
    require("月別の数値表" in index, "monthly table disclosure missing")
    require("平均日最高" in index and "平均日最低" in index, "monthly high-low columns missing")
    require('id="climateToggle"' in index and 'aria-pressed="false"' in index, "climate overlay toggle missing")
    require('data-src="./data/koppen-geiger-1991-2020.png"' in index, "climate overlay asset missing")
    require("ケッペン＝ガイガー気候区分" in index and "1991–2020年・0.1°版" in index, "climate overlay disclosure missing")
    require("国・地域：—｜周辺：—" in index, "country and nearby-place placeholder missing")
    require("1:50m Admin 0 Countries / 1:10m Populated Places" in index, "country/capital source disclosure missing")

    require("https://power.larc.nasa.gov/api/temporal/climatology/point" in app, "POWER endpoint mismatch")
    require("https://power.larc.nasa.gov/api/temporal/daily/point" in app, "POWER daily endpoint mismatch")
    for parameter in ("T2M", "PRECTOTCORR", "ALLSKY_SFC_SW_DWN", "RH2M"):
        require(parameter in app, f"missing POWER parameter {parameter}")
    for parameter in ("T2M_MAX", "T2M_MIN"):
        require(parameter in app, f"missing POWER daily parameter {parameter}")
    require('const DAILY_PARAMETERS = ["T2M_MAX", "T2M_MIN", "ALLSKY_SFC_SW_DWN", "RH2M"]' in app, "daily solar or humidity parameter missing")
    require('start: "1991"' in app and 'end: "2020"' in app, "climatology window mismatch")
    require('start: "19910101"' in app and 'end: "20201231"' in app, "daily window mismatch")
    require('"time-standard": "LST"' in app, "daily time standard mismatch")
    require('credentials: "omit"' in app, "cross-origin credentials must be omitted")
    require('referrerPolicy: "no-referrer"' in app, "POWER request referrer policy missing")
    require("AbortController" in app and "requestSerial" in app, "stale-response protection missing")
    require("localStorage" not in app and "sessionStorage" not in app, "comparison state must stay memory-only")
    require("innerHTML" not in app and "outerHTML" not in app, "unsafe HTML insertion detected")
    require("Math.atan(Math.sinh(mercator))" in app, "inverse Web Mercator formula missing")
    require("Math.log((1 + sine) / (1 - sine))" in app, "forward Web Mercator formula missing")
    require("const METEOROLOGY_LAT_STEP = 0.5" in app, "meteorology latitude step missing")
    require("const METEOROLOGY_LON_STEP = 0.625" in app, "meteorology longitude step missing")
    require("gridLongitude - METEOROLOGY_LON_STEP / 2" in app, "meteorology grid boundary calculation missing")
    require("gridLatitude - METEOROLOGY_LAT_STEP / 2" in app, "meteorology grid boundary calculation missing")
    require("function wrapWorldX(value)" in app, "continuous longitude wrapper missing")
    require("state.centerX = wrapWorldX(centerX)" in app, "map center must wrap east-west")
    require("for (const offset of [-MAP_SIZE, 0, MAP_SIZE])" in app, "selection copies must wrap east-west")
    require("point.x < 0" not in app and "point.x > MAP_SIZE" not in app, "wrapped map clicks must accept repeated worlds")
    require('addEventListener("wheel", zoomFromWheel, { passive: false })' in app, "wheel zoom contract missing")
    require('addEventListener("pointerdown", beginDrag)' in app, "drag start contract missing")
    require('addEventListener("pointermove", moveDrag)' in app, "drag move contract missing")
    require("if (state.zoom < 8)" not in app, "point selection must not change zoom")
    require("r: 2.2 / state.zoom" in app and "selection-cross" not in app, "selection point must stay visually small")
    require("function averageByCalendarDay(payload, key)" in app, "daily calendar aggregation missing")
    require("function loadJapanClimate(cell, requestSerial)" in app and "function updateJapanMap()" in app,
            "Japan point or map integration missing")
    require("function loadJapanHumidityMapChunk(prefix)" in app, "Japan humidity map integration missing")
    require('"humidity", "RH2M"' in app and 'RH2M: japanMonthlySeries(perCell.humidity, "humidity")' in app,
            "Japan humidity point integration missing")
    require("function averageDailyValuesByMonth(payload, key)" in app, "monthly daily-extreme aggregation missing")
    require("function renderDailySolarChart(payload" in app, "daily solar chart missing")
    require("各暦日の平均全天日射量" in index, "daily solar chart label missing")
    require("function renderDailyHumidityChart(payload" in app, "daily humidity chart missing")
    require("各暦日の日平均相対湿度" in index, "daily humidity chart label missing")
    require("function monthlyPrecipitationTotals(payload)" in app, "monthly precipitation conversion missing")
    require("28 + 8 / 30" in app and "AVERAGE_DAYS_PER_YEAR" in app, "climatology day counts missing")
    require("cell.colSpan = 6" in app, "monthly table fallback span mismatch")
    require('model.kind === "temperature" ? 5' in app and "tick === 0 || tick === 30" in app, "temperature axis interval or emphasis missing")
    require('viewBox="0 0 360 156"' in index, "temperature chart height mismatch")
    require("chart-gridline-emphasis" in styles and "chart-axis-label-emphasis" in styles, "temperature axis emphasis style missing")
    require("./data/world-50m.geojson" in app, "Natural Earth 1:50m map path missing")
    require("function geometryContainsPoint(" in app and "function countryAt(" in app, "country lookup missing")
    require("function nearestPlace(" in app and "function describeLocation(" in app, "nearby-place location rendering missing")
    require("country.properties.capital" in app and "周辺：${location.areaLabel}" in app, "country/area rendering missing")
    require("function toggleClimateLayer(" in app and "KOPPEN_CLASSES" in app, "climate overlay interaction missing")
    require("const WEATHER_LAYERS =" in app and "function updateWeatherLayer(" in app, "weather map-layer controller missing")
    require('`./data/climate-layers/${state.weatherLayer}-${state.weatherPeriod}.png`' in app, "weather layer asset path missing")
    require("weatherLayerOpacity" in app and "setWeatherVisibility" in app, "weather layer display interaction missing")
    require("function beginResultPanelDrag(" in app and "function moveResultPanelDrag(" in app, "floating-panel drag interaction missing")
    require("function beginResultPanelResize(" in app and "function moveResultPanelResize(" in app, "floating-panel resize interaction missing")
    require("function setResultPanelPage(" in app and "function moveResultPanelTab(" in app, "result-panel tab interaction missing")
    require("function setReferenceFromCurrent(" in app, "reference-location action missing")
    require("function toggleComparison(" in app and "function clearReference(" in app, "comparison toggle or clear action missing")
    require("function activeReferenceRecord(" in app and "chart-reference-series" in app, "comparison overlay rendering missing")
    require('id="toggleSeasonShift"' in index and 'id="seasonShiftStatus"' in index, "season alignment controls missing")
    require("function seasonShiftActive(" in app and "Bの元の日付" in app and "seasonShifted" in app, "season alignment/readout missing")
    require("referenceRecord" in app and "comparisonEnabled" in app, "comparison state missing")
    require("function boundedChartWindow(" in app and "function setDailyChartWindow(" in app, "shared chart viewport missing")
    require("function chartLocationGroups(" in app and "group.name" in app, "named chart legends missing")
    require("function swapLocations(" in app, "A/B swap missing")
    require("#2463b4" in app and "#bd4818" in app, "A/B location colors missing")
    require(".chart-reference-series { opacity: 1; stroke-dasharray: none; }" in styles, "baseline curves must be solid and opaque")
    require("chart-line-outline" in app and "data-outline-for" in app and "swatch-outlined" in styles, "baseline temperature outline and matching legend missing")
    require("model.pinch" in app and 'svg.addEventListener("wheel"' in app, "chart zoom gestures missing")
    require("chart-readout-values" in app and 'event.key === "ArrowLeft"' in app, "accessible exact-value chart readout missing")
    require("resultPanelScale" in app and "0.65" in app and "1.45" in app, "floating-panel scale bounds missing")
    require(".climate-raster" in styles and ".climate-legend" in styles and ".country-border" in styles, "climate overlay style missing")
    require(".layer-panel" in styles and ".weather-layer-buttons" in styles and ".weather-legend" in styles, "left layer-panel styles missing")
    require(".weather-raster" in styles and "image-rendering: pixelated" in styles, "native-grid raster rendering missing")
    require("aspect-ratio: 4 / 3" in styles and ".panel-resize-handle" in styles, "taller floating-panel styles missing")
    require(".result-tabs" in styles and ".result-pages" in styles and ".result-page[hidden]" in styles, "tabbed panel styles missing")
    require(".reference-cell" in styles and ".chart-reference-series" in styles, "comparison marker or chart style missing")

    require(".table-scroll" in styles and "overflow: auto" in styles, "narrow-screen table overflow guard missing")
    require("@media (max-width: 760px)" in styles, "mobile layout missing")
    require("touch-action: none" in styles, "map pan contract missing")
    require("height: calc(100svh - 43px)" in styles, "desktop map-first viewport contract missing")

    collection = json.loads((ROOT / "data/world-50m.geojson").read_text(encoding="utf-8"))
    require(collection.get("type") == "FeatureCollection", "world map is not a FeatureCollection")
    features = collection.get("features")
    require(isinstance(features, list) and 230 <= len(features) <= 270, "unexpected Natural Earth feature count")
    verify_plant_catalog(app)
    coordinate_count = 0
    capital_count = 0
    for feature in features:
        require(set(feature) == {"type", "properties", "geometry"}, "unexpected GeoJSON feature keys")
        properties = feature.get("properties", {})
        require(set(properties) <= {"name", "code", "capital"}, "world map exposes unnecessary properties")
        require(isinstance(properties.get("name"), str) and properties["name"], "country name missing")
        require(re.fullmatch(r"[A-Z0-9-]{3}", str(properties.get("code", ""))) is not None, "country code missing")
        if "capital" in properties:
            require(isinstance(properties["capital"], str) and properties["capital"], "invalid capital name")
            capital_count += 1
        geometry = feature.get("geometry", {})
        require(geometry.get("type") in {"Polygon", "MultiPolygon"}, "unsupported world geometry")
        for coordinate in all_coordinates(geometry.get("coordinates")):
            coordinate_count += 1
            longitude, latitude = coordinate[:2]
            require(-180.000001 <= longitude <= 180.000001 and -90 <= latitude <= 90, "world coordinate out of range")
    require(coordinate_count > 50_000, "world map geometry is unexpectedly sparse")
    require(capital_count >= 200, "capital coverage is unexpectedly sparse")
    places_source = collection.get("placesSource", {})
    require(places_source.get("dataset") == "Natural Earth 1:10m Populated Places Simple", "place dataset mismatch")
    require(places_source.get("version") == "5.1.2", "place dataset version mismatch")
    require(str(places_source.get("url", "")).startswith("https://naciscdn.org/naturalearth/"), "place dataset URL mismatch")
    places = collection.get("places")
    require(isinstance(places, list) and 2_500 <= len(places) <= 3_500, "unexpected nearby-place count")
    country_codes = {feature["properties"]["code"] for feature in features}
    for place in places:
        require(set(place) == {"n", "c", "a", "x", "y", "q"}, "unexpected nearby-place keys")
        require(isinstance(place["n"], str) and place["n"], "nearby-place name missing")
        require(place["c"] in country_codes, "nearby-place country code mismatch")
        require(isinstance(place["a"], str), "nearby-place admin name invalid")
        require(isinstance(place["x"], (int, float)) and -180 <= place["x"] <= 180, "nearby-place longitude invalid")
        require(isinstance(place["y"], (int, float)) and -90 <= place["y"] <= 90, "nearby-place latitude invalid")
        require(place["q"] in {"c", "a", "p"}, "nearby-place category invalid")
    require(any(place["n"] == "Tokyo" and place["c"] == "JPN" for place in places), "Tokyo reference place missing")
    require(any(place["n"] == "Osh" and place["c"] == "KGZ" for place in places), "Osh comparison place missing")

    overlay = (ROOT / "data/koppen-geiger-1991-2020.png").read_bytes()
    require(overlay.startswith(b"\x89PNG\r\n\x1a\n"), "climate overlay is not PNG")
    width, height = struct.unpack(">II", overlay[16:24])
    require((width, height) == (4096, 4096), "climate overlay dimensions mismatch")
    require(len(overlay) < 500_000, "climate overlay is unexpectedly large")

    climate_manifest = json.loads((ROOT / "data/climate-layers/manifest.json").read_text(encoding="utf-8"))
    require(climate_manifest.get("schema_version") == 1, "climate-layer manifest schema mismatch")
    require(climate_manifest.get("product") == "plant-climate-mesh", "climate-layer manifest product mismatch")
    require(climate_manifest.get("climatology_window") == {"start": 1991, "end": 2020}, "climate-layer period mismatch")
    require(climate_manifest.get("projection") == "EPSG:3857", "climate-layer projection mismatch")
    require(climate_manifest.get("image_size") == [2048, 2048], "climate-layer image size mismatch")
    require(set(climate_manifest.get("layers", {})) == set(CLIMATE_LAYER_KEYS), "climate-layer family mismatch")
    manifest_files = set()
    for key in CLIMATE_LAYER_KEYS:
        layer = climate_manifest["layers"][key]
        require(set(layer.get("periods", {})) == set(CLIMATE_LAYER_PERIODS), f"climate-layer periods mismatch: {key}")
        for period in CLIMATE_LAYER_PERIODS:
            record = layer["periods"][period]
            relative = f"data/climate-layers/{record['file']}"
            require(relative in CLIMATE_LAYER_FILES, f"unexpected climate-layer file: {relative}")
            raw = (ROOT / relative).read_bytes()
            require(raw.startswith(b"\x89PNG\r\n\x1a\n"), f"climate layer is not PNG: {relative}")
            width, height = struct.unpack(">II", raw[16:24])
            require((width, height) == (2048, 2048), f"climate-layer dimensions mismatch: {relative}")
            require(len(raw) == record["bytes"], f"climate-layer byte count mismatch: {relative}")
            require(hashlib.sha256(raw).hexdigest() == record["sha256"], f"climate-layer checksum mismatch: {relative}")
            require(len(raw) < 500_000, f"climate-layer file is unexpectedly large: {relative}")
            manifest_files.add(relative)
    require(manifest_files == CLIMATE_LAYER_FILES, "climate-layer manifest coverage mismatch")

    japan_catalog = json.loads((ROOT / "data/japan-1km/catalog.json").read_text(encoding="utf-8"))
    require(len(japan_catalog["prefixes"]) == 176, "Japan mesh prefix coverage mismatch")
    for prefix, count in japan_catalog["prefixes"].items():
        raw = gzip.decompress((ROOT / f"data/japan-1km/map-{prefix}.bin.gz").read_bytes())
        require(len(raw) == count * (4 + 13 * 3 * 2), f"Japan map chunk length mismatch: {prefix}")
        codes = struct.unpack_from(f"<{count}I", raw)
        require(all(code // 10000 == int(prefix) for code in codes), f"Japan mesh prefix mismatch: {prefix}")
        require(all(first < second for first, second in zip(codes, codes[1:])), f"Japan mesh order mismatch: {prefix}")
        humidity_raw = gzip.decompress((ROOT / f"data/japan-1km/map-humidity-{prefix}.bin.gz").read_bytes())
        require(len(humidity_raw) == count * (4 + 13 * 2), f"Japan humidity map chunk length mismatch: {prefix}")
        require(struct.unpack_from(f"<{count}I", humidity_raw) == codes,
                f"Japan humidity map mesh order mismatch: {prefix}")
        daily_humidity = gzip.decompress((ROOT / f"data/japan-1km/daily-humidity-{prefix}.bin.gz").read_bytes())
        require(len(daily_humidity) == count * 366 * 2, f"Japan daily humidity chunk length mismatch: {prefix}")
    for layer in ("temperature", "precipitation", "solar", "humidity"):
        for period in CLIMATE_LAYER_PERIODS:
            raw = (ROOT / f"data/japan-1km/overview-{layer}-{period}.png").read_bytes()
            require(raw.startswith(b"\x89PNG\r\n\x1a\n") and struct.unpack(">II", raw[16:24]) == (2048, 2048),
                    f"Japan overview image mismatch: {layer}/{period}")
    mask = (ROOT / "data/japan-1km/overview-mask.png").read_bytes()
    require(mask.startswith(b"\x89PNG\r\n\x1a\n") and struct.unpack(">II", mask[16:24]) == (2048, 2048),
            "Japan missing-data mask mismatch")

    require("plant-climate-map/sitemap.xml" in robots, "robots sitemap mismatch")
    require("plant-climate-map/" in sitemap, "sitemap URL mismatch")
    require("deploy-pages@" in workflow and "privacy_gate.py" in workflow, "verified Pages workflow missing")
    require("permissions: {}" in workflow, "workflow must default to no permissions")

    hook = (ROOT / ".githooks/pre-push").read_text(encoding="utf-8")
    require("python3 scripts/privacy_gate.py" in hook, "pre-push privacy gate missing")
    require("git diff --check" in hook, "pre-push whitespace gate missing")

    subprocess.run(["node", "--check", str(ROOT / "app.js")], check=True)
    verify_plant_chunk_loading()
    verify_comparison_math()
    verify_map_context()
    verify_globe_math()
    verify_geography()
    subprocess.run(["node", "--check", str(ROOT / "globe.js")], check=True)
    subprocess.run(["node", "--check", str(ROOT / "map-context.js")], check=True)
    print(json.dumps({
        "status": "ok",
        "source_files": len(actual_files),
        "deploy_files": len(DEPLOY_FILES),
        "world_features": len(features),
        "world_coordinates": coordinate_count,
        "nearby_places": len(places),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
