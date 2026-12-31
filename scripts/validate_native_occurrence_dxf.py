from pathlib import Path
import sys,json,math,re,collections,hashlib
import ezdxf
from OCP.STEPControl import STEPControl_Reader
from OCP.TopAbs import TopAbs_SOLID, TopAbs_FACE
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
from OCP.IFSelect import IFSelect_RetDone
from ezdxf.math import Vec3
def count(s,kind):
 e=TopExp_Explorer(s,kind);n=0
 while e.More():n+=1;e.Next()
 return n
def bbox(s):
 b=Bnd_Box();BRepBndLib.AddOptimal_s(s,b,False,False);a,z=b.CornerMin(),b.CornerMax();return (a.X(),a.Y(),a.Z(),z.X(),z.Y(),z.Z())
def source_info(p):
 r=STEPControl_Reader();assert r.ReadFile(str(p))==IFSelect_RetDone
 r.TransferRoots();s=r.OneShape()
 b=bbox(s); source_spans=[b[i+3]-b[i] for i in range(3)]
 e=TopExp_Explorer(s,TopAbs_SOLID);solids=[]
 while e.More():solids.append(TopoDS.Solid(e.Current()));e.Next()
 occ_bounds=[bbox(sld) for sld in solids]
 # Native source labels from an independent reader cannot be interpreted as purchase BOM.
 return {'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'bytes':p.stat().st_size,
         'native_solids':len(solids),'native_faces':count(s,TopAbs_FACE),'bbox':b,'spans_mm':source_spans,
         'valid_brep':bool(BRepCheck_Analyzer(s).IsValid()),'occurrence_bounds':occ_bounds}
def vbox(ent):
 t=ent.dxftype()
 if t=='LINE':
  p,q=ent.dxf.start,ent.dxf.end
  return min(p.x,q.x),min(p.y,q.y),max(p.x,q.x),max(p.y,q.y)
 if t=='CIRCLE':
  c=ent.dxf.center;r=ent.dxf.radius;return c.x-r,c.y-r,c.x+r,c.y+r
 if t=='ARC':
  c=ent.dxf.center;r=ent.dxf.radius;a=ent.dxf.start_angle%360;b=ent.dxf.end_angle%360;s=(b-a)%360
  ang=[a,b]+[x for x in (0,90,180,270) if (x-a)%360<=s+1e-9]
  pts=[(c.x+r*math.cos(math.radians(x)),c.y+r*math.sin(math.radians(x))) for x in ang]
  return min(x for x,y in pts),min(y for x,y in pts),max(x for x,y in pts),max(y for x,y in pts)
def audit(p,src):
 d=json.loads((p/'out.json').read_text());s=d['primary_drawing'];doc=ezdxf.readfile(p/'out.dxf');auditor=doc.audit();ms=doc.modelspace()
 measured=[]
 dims=[d for d in s['dimensions'] if d['type'] in ('LINEAR_H','LINEAR_V')]
 unused=list(dims)
 for ent in ms.query('DIMENSION'):
  a=ent.dxf.get('defpoint2');b=ent.dxf.get('defpoint3')
  if a is None or b is None or not unused:continue
  def err(pl):
   p,q=pl['definition_points'];u=(p['x'],p['y']);v=(q['x'],q['y'])
   return min(math.dist((a.x,a.y),u)+math.dist((b.x,b.y),v),math.dist((a.x,a.y),v)+math.dist((b.x,b.y),u))
  plan=min(unused,key=err)
  if err(plan)>0.001:continue
  unused.remove(plan)
  meas=float(ent.get_measurement())*float(ent.override().get('dimlfac',1.))
  block=doc.blocks.get(ent.dxf.geometry)
  labels=[getattr(t,'text','') for t in block if t.dxftype()=='MTEXT']
  text=labels[0].replace(',','.') if labels else ''
  try:
   numeric=float(text);display_error=abs(numeric-meas);precision=int(ent.override().get('dimdec',1)); display_ok=display_error<=0.5*10**(-precision)+1e-7
  except ValueError:display_ok=False;display_error=None
  measured.append({'block':ent.dxf.geometry,'planned_block':plan['block'],'plan':plan['measurement'],'readback':meas,'measurement_error':abs(meas-plan['measurement']),'display':text,'display_error':display_error,'display_ok':display_ok})
 visible=[e for e in ms if e.dxf.layer=='VISIBLE'];boxes=[vbox(e) for e in visible];boxes=[b for b in boxes if b]
 xyz=src['spans_mm'];view_axes={'FRONT':(0,2),'TOP':(0,1),'LEFT':(1,2),'RIGHT':(1,2),'BOTTOM':(0,1)}
 vstats=[]
 for v,pos in s['view_positions_mm'].items():
  if v not in view_axes or v in s['broken_views']:continue
  b=(pos['min_x'],pos['min_y'],pos['max_x'],pos['max_y'])
  bb=[q for q in boxes if q[0]>=b[0]-0.05 and q[1]>=b[1]-0.05 and q[2]<=b[2]+0.05 and q[3]<=b[3]+0.05]
  if not bb:
   vstats.append({'view':v,'entity_count':0});continue
  merged=(min(x[0] for x in bb),min(x[1] for x in bb),max(x[2] for x in bb),max(x[3] for x in bb))
  # Actual view geometry still in model space for default scale. Use metadata's ratio when custom.
  planned=next(q for q in s['projection_extent_checks'] if q['view']==v)
  axis=view_axes[v];scale=[planned['expected_extent_mm'][i]/s['size_xyz_mm'][axis[i]] for i in range(2)]
  expected=[xyz[j]*scale[i] for i,j in enumerate(axis)];actual=[merged[2]-merged[0],merged[3]-merged[1]]
  vstats.append({'view':v,'entity_count':len(bb),'expected':expected,'actual':actual,'abs_delta':[abs(x-y) for x,y in zip(expected,actual)]})
 texts=[e for e in ms.query('TEXT') if e.dxf.layer=='BORDER_TITLE']
 code_re=re.compile(re.escape(s['drawing_no'])+r'-(\d+)$')
 rows=[]
 seqtexts=[e for e in texts if e.dxf.text.isdecimal()]
 for e in texts:
  m=code_re.fullmatch(e.dxf.text)
  if not m:continue
  x,y=e.dxf.align_point.x,e.dxf.align_point.y
  matches=[q for q in seqtexts if abs(q.dxf.align_point.y-y)<1e-6 and q.dxf.align_point.x<x]
  if not matches:continue
  q=max(matches,key=lambda t:t.dxf.align_point.x)
  rows.append({'seq':int(q.dxf.text),'code_source_seq':int(m[1])})
 balloons=[];leader_lines=[];balloon_text_boxes=[];c=s.get('bom_annotation_coverage') or {};anchors=c.get('source_visible_edge_anchors_mm',{})
 for ins in ms.query('INSERT'):
  if 'BALLOON' not in ins.dxf.name:continue
  attr=next((a for a in ins.attribs if a.dxf.tag=='ITEM_NO'),None)
  item=attr.dxf.text if attr is not None else None
  if item is None:continue
  ll=next((x for x in ins.virtual_entities() if x.dxftype()=='LINE'),None)
  if ll is None:continue
  tip=[ll.dxf.start.x,ll.dxf.start.y];verified=anchors.get(item)
  from shapely.geometry import LineString
  leader_lines.append(LineString([tip,(ll.dxf.end.x,ll.dxf.end.y)]))
  from ezdxf import bbox as dxf_bbox
  tb=dxf_bbox.extents([attr]);balloon_text_boxes.append((tb.extmin.x,tb.extmin.y,tb.extmax.x,tb.extmax.y) if tb.has_data else None)
  balloons.append({'item':int(item),'tip':tip,'source_edge_anchor':verified,
                   'tip_error_mm':math.dist(tip,verified) if verified else None})
 orig=s.get('bom_occurrences',[])
 source_bounds=src['occurrence_bounds']
 bound_deltas=[max(abs(x-y) for x,y in zip(row['bbox_3d_mm'],source_bounds[row['seq']-1])) for row in orig if 0<row['seq']<=len(source_bounds)]
 return {'dxf_version':doc.dxfversion,'dxf_audit_errors':len(auditor.errors),'dxf_audit_fixes':len(auditor.fixes),
         'top_level_entities':len(ms),'visible_entity_count':len(visible),'layer_counts':dict(collections.Counter(e.dxf.layer for e in ms)),
         'native_linear_dims':len(dims),'native_linear_matched':len(measured),'linear_verified':sum(r['measurement_error']<=1e-4 and r['display_ok'] for r in measured),
         'linear_dimensions':measured,'orthographic_readback':vstats,'layout_conflicts':s['layout_geometry_conflicts'],
         'bom_table_rows':len(rows),'bom_row_identity_errors':sum(r['seq']!=r['code_source_seq'] for r in rows),
         'bom_rows':rows,'balloons':balloons,'balloon_count':len(balloons),
         'proper_leader_crossing_pairs':sum(a.crosses(b) for i,a in enumerate(leader_lines) for b in leader_lines[:i]),
         'balloon_text_bbox_overlap_pairs':sum(min(a[2],b[2])-max(a[0],b[0])>1e-6 and min(a[3],b[3])-max(a[1],b[1])>1e-6 for i,a in enumerate(balloon_text_boxes) if a for b in balloon_text_boxes[:i] if b),
         'verified_native_anchor_count':len(anchors),'balloons_on_exact_anchor':sum(r['tip_error_mm'] is not None and r['tip_error_mm']<=1e-4 for r in balloons),
         'verified_source_names':sum(bool(r.get('source_product_name')) for r in orig),
         'bom_occurrence_count':len(orig),'max_ordered_occurrence_bbox_delta_mm':max(bound_deltas,default=None),
         'occurrence_signature':d['original_occurrence_signature'],
         'source_topology_valid_cli':d['source_topology_valid'],'run':json.loads((p/'status.json').read_text()) if (p/'status.json').exists() else None,'source':src}
if __name__=='__main__':
 import argparse
 parser=argparse.ArgumentParser(description="Independently reopen original STEP and CLI DXF/JSON; audit occurrence IDs, dimensions and native visible-edge balloon anchors.")
 parser.add_argument("source",type=Path)
 parser.add_argument("result_dir",type=Path,help="Directory containing CLI out.dxf and out.json")
 parser.add_argument("--audit-out",type=Path,default=None)
 args=parser.parse_args()
 result=audit(args.result_dir, source_info(args.source))
 target=args.audit_out or args.result_dir/"audit.json"
 target.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
 print(json.dumps({k:v for k,v in result.items() if k not in ("source","linear_dimensions","orthographic_readback","bom_rows","balloons")},ensure_ascii=False,indent=2))
