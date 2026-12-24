bl_info = {'name':'Olympus Blender Bridge','author':'Olympus Engine','version':(0,7,0),'blender':(4,0,0),'location':'View3D > Sidebar > Olympus','category':'Import-Export'}
import copy, uuid
import bpy, json, math, os, hashlib, time, traceback, base64, zlib, textwrap
from pathlib import Path
from mathutils import Matrix, Quaternion, Vector
from bpy_extras.io_utils import ImportHelper
from bpy.props import StringProperty, BoolProperty
# Y-up to Z-up, preserving handedness. Verify orientation against Player.
C=Matrix(((1,0,0),(0,0,-1),(0,1,0)))
def vec(d,default=0): return Vector(tuple(float(d.get(k,default)) for k in 'xyz'))
def mesh_for(n):
    p=n['primitive']; size=vec(p['size']); x,y,z=(abs(a)/2 for a in size); kind=p['kind']
    # Native Olympus face order and top-left texture coordinates (Mesh.cs).
    quad=[(0,1),(1,1),(1,0),(0,0)]
    if kind=='Plane':
        v=[(-x,0,z),(x,0,z),(x,0,-z),(-x,0,-z)]; f=[(0,1,2,3)]; face_uv=[quad]
    elif kind in ('Cylinder','Capsule'):
        count=max(8,min(64,int(p.get('radialSegments',32))))
        v=[(x*math.cos(i*2*math.pi/count),h,z*math.sin(i*2*math.pi/count)) for h in (-y,y) for i in range(count)]
        f=[tuple(range(count)),tuple(reversed(range(count,2*count)))]; face_uv=[]
        for face in f:
            face_uv.append([(math.cos((i%count)*2*math.pi/count)*.5+.5,math.sin((i%count)*2*math.pi/count)*.5+.5) for i in face])
        for i in range(count):
            j=(i+1)%count; f.append((i,i+count,j+count,j)); face_uv.append([(i/count,1),(i/count,0),((i+1)/count,0),((i+1)/count,1)])
    else:
        v=[(-x,-y,-z),(x,-y,-z),(x,y,-z),(-x,y,-z),(-x,-y,z),(x,-y,z),(x,y,z),(-x,y,z)]
        f=[(4,5,6,7),(1,0,3,2),(5,1,2,6),(0,4,7,3),(7,6,2,3),(0,1,5,4)]
        face_uv=[quad]*6
    m=bpy.data.meshes.new(n['name']); m.from_pydata([C@Vector(a) for a in v],[],f); m.update()
    uv=m.uv_layers.new(name='Olympus native UV')
    for poly, coords in zip(m.polygons,face_uv):
        for li, pair in zip(poly.loop_indices,coords): uv.data[li].uv=pair
    return m

def asset_path(root, value):
    if not isinstance(value,str) or not value.startswith('res://'): return None
    p=(root/value[6:]).resolve()
    return p if p.is_relative_to(root.resolve()) and p.is_file() else None

def pbr_material(n, root, images, missing):
    p=n['primitive'].get('material',{}); asset=n.get('materialAssets',{}).get('0',''); path=asset_path(root,asset); a={}
    if path:
        try: a=json.loads(path.read_text(encoding='utf-8-sig'))
        except Exception: missing.add(asset)
    elif asset: missing.add(asset)
    def color(key,fallback):
        c=a.get(key); return tuple(c.get(k,1) for k in 'rgba') if isinstance(c,dict) else tuple(fallback.get(k,1) for k in 'xyzw')
    rgba=color('baseColor',p.get('baseColorFactor',{})); m=bpy.data.materials.new(a.get('name') or os.path.basename(asset) or 'Olympus material '+str(p.get('materialIndex',-1))); m.diffuse_color=rgba; m['olympus_asset']=asset; m.use_nodes=True
    nodes=m.node_tree.nodes; links=m.node_tree.links; bs=nodes.get('Principled BSDF'); bs.inputs['Base Color'].default_value=rgba; bs.inputs['Metallic'].default_value=a.get('metallic',p.get('metallicFactor',0)); bs.inputs['Roughness'].default_value=a.get('roughness',p.get('roughnessFactor',.5)); bs.inputs['IOR'].default_value=p.get('indexOfRefraction',1.5); bs.inputs['Transmission Weight'].default_value=a.get('transmissionFactor',p.get('transmissionFactor',0)); bs.inputs['Alpha'].default_value=rgba[3]; bs.inputs['Emission Color'].default_value=color('emissiveColor',p.get('emissiveFactor',{'x':0,'y':0,'z':0,'w':1})); bs.inputs['Emission Strength'].default_value=a.get('emissiveStrength',p.get('emissiveStrength',1))
    uv=n.get('materialUvOverrides',{}).get('0',{}); coord=nodes.new('ShaderNodeTexCoord'); mapping=nodes.new('ShaderNodeMapping'); links.new(coord.outputs['UV'],mapping.inputs['Vector']); mapping.inputs['Scale'].default_value=(uv.get('tilingU',a.get('uvTilingU',1)),uv.get('tilingV',a.get('uvTilingV',1)),1); mapping.inputs['Location'].default_value=(uv.get('offsetU',a.get('uvOffsetU',0)),uv.get('offsetV',a.get('uvOffsetV',0)),0); mapping.inputs['Rotation'].default_value[2]=math.radians(uv.get('rotationDegrees',a.get('uvRotationDegrees',0)))
    flip=nodes.new('ShaderNodeMapping'); flip.label='Olympus top-left to Blender UV'; flip.inputs['Scale'].default_value=(1,-1,1); flip.inputs['Location'].default_value=(0,1,0); links.new(mapping.outputs['Vector'],flip.inputs['Vector'])
    textures=dict(a.get('textures',{})); textures.update(p.get('textureOverrides',{}))
    def tex(k,linear=False):
        value=textures.get(k); path=asset_path(root,value)
        if not path:
            if value: missing.add(value)
            return None
        key=(str(path),linear)
        if key not in images:
            try:
                im=bpy.data.images.load(str(path),check_existing=False); im.colorspace_settings.name='Non-Color' if linear else 'sRGB'; images[key]=im
            except Exception: missing.add(value); return None
        t=nodes.new('ShaderNodeTexImage'); t.image=images[key]; links.new(flip.outputs['Vector'],t.inputs['Vector']); return t
    t=tex('BaseColor')
    if t: links.new(t.outputs['Color'],bs.inputs['Base Color'])
    t=tex('MetallicRoughness',True)
    if t:
        sep=nodes.new('ShaderNodeSeparateColor'); links.new(t.outputs['Color'],sep.inputs['Color']); links.new(sep.outputs['Green'],bs.inputs['Roughness']); links.new(sep.outputs['Blue'],bs.inputs['Metallic'])
    else:
        for k in ('Metallic','Roughness'):
            t=tex(k,True)
            if t: links.new(t.outputs['Color'],bs.inputs[k])
    t=tex('Normal',True)
    if t:
        normal=nodes.new('ShaderNodeNormalMap'); normal.inputs['Strength'].default_value=a.get('normalStrength',p.get('normalScale',1)); links.new(t.outputs['Color'],normal.inputs['Color']); links.new(normal.outputs['Normal'],bs.inputs['Normal'])
    return m

LOG=Path(bpy.utils.user_resource('CONFIG')) / 'olympus_blender_bridge.log'
ACTIVE=None
DEFAULT_SCENE='' 
def config_path():
    return Path(bpy.utils.user_resource('CONFIG')) / 'olympus_blender_bridge.json'
def last_scene():
    try:
        value=json.loads(config_path().read_text(encoding='utf-8')).get('last_scene')
        if isinstance(value,str) and value: return value
    except (OSError,ValueError,TypeError,AttributeError): pass
    return DEFAULT_SCENE
def remember_scene(path):
    try:
        p=config_path(); p.parent.mkdir(parents=True,exist_ok=True)
        tmp=p.with_suffix('.tmp'); tmp.write_text(json.dumps({'last_scene':str(Path(path).resolve())},ensure_ascii=False),encoding='utf-8'); tmp.replace(p)
    except OSError as e: print('Olympus: cannot save last path: '+str(e),flush=True)

def log(message):
    line=time.strftime('%H:%M:%S')+' | '+message
    print(line,flush=True)
    try:
        LOG.parent.mkdir(parents=True,exist_ok=True)
        with LOG.open('a',encoding='utf-8') as f: f.write(line+'\n')
    except OSError: pass

class OLYMPUS_OT_import(bpy.types.Operator,ImportHelper):
    bl_idname='olympus.import_scene'; bl_label='Importer Main.scene'; bl_options={'REGISTER'}
    bl_description = 'Importer une scène Olympus sans modifier le fichier original. Exemple : charger Olympus Market pour examiner ses murs et ses matériaux.'
    browse:BoolProperty(default=False, options={'HIDDEN'})
    @classmethod
    def description(cls, context, properties):
        if properties.browse: return 'Choisir un autre fichier .scene. Exemple : ouvrir une sauvegarde ou un autre niveau. Le chemin est mémorisé après un import réussi.'
        return 'Importer directement la dernière scène utilisée, avec ses objets et matériaux. Exemple : rouvrir Olympus Market sans rechercher son fichier. Une nouvelle collection est créée ; la source reste intacte.'
    filename_ext='.scene'; filter_glob:StringProperty(default='*.scene',options={'HIDDEN'})
    def invoke(self,context,event):
        self.filepath=last_scene()
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}
    def execute(self,context):
        global ACTIVE
        if ACTIVE is not None: return {'CANCELLED'}
        self.root=None; self.timer=None; self.progress=False; self.undo=None; self.snapshot=None; self.objs={}; self.meshes={}; self.mats={}; self.groups={}; self.index=0; self.phase=0; self.started=time.monotonic(); self.status='Initialisation'; self.wm=context.window_manager; self.prefs=context.preferences.edit
        try:
            LOG.parent.mkdir(parents=True,exist_ok=True)
            log('START v0.7.0 Blender '+bpy.app.version_string+' | '+self.filepath)
            self.asset_root=Path(self.filepath).resolve().parent.parent; self.images={}; self.missing=set(); self.raw=Path(self.filepath).read_bytes(); self.nodes=json.loads(self.raw.decode('utf-8-sig'))['nodes']; ids=[n['persistentId'] for n in self.nodes]; idset=set(ids)
            if len(ids)!=len(idset) or any(n.get('parentPersistentId') and n['parentPersistentId'] not in idset for n in self.nodes): raise ValueError('Identifiants ou parents invalides')
            log(f'Parsed {len(ids)} nodes')
            log("Preparing undo settings"); self.undo=self.prefs.use_global_undo; self.prefs.use_global_undo=False; log("Undo settings ready")
            log('Creating root collection'); self.root=bpy.data.collections.new('Olympus | '+os.path.basename(self.filepath)); context.scene.collection.children.link(self.root); self.root['olympus_source']=self.filepath; self.root['olympus_sha256']=hashlib.sha256(self.raw).hexdigest()
            log('Root ready; snapshot deferred until after object import'); self.root['olympus_snapshot_encoding']='zlib+base64'; self.root['olympus_snapshot_pending']=True
            log('Creating child collections');
            for label in ('Geometry','Hierarchy','Lights and probes','Hidden and deleted'):
                g=bpy.data.collections.new(label); self.root.children.link(g); self.groups[label]=g
            log('Child collections ready'); self.wm.progress_begin(0,max(1,len(ids)*2)); self.progress=True
            self.timer=self.wm.event_timer_add(0.01,window=context.window); self.wm.modal_handler_add(self); ACTIVE=self
            log('Collections ready; modal import started'); return {'RUNNING_MODAL'}
        except Exception:
            self.finish(context,False,traceback.format_exc()); return {'CANCELLED'}
    def create(self,n):
        objs=self.objs; meshes=self.meshes; mats=self.mats; groups=self.groups
        kind=n['kind']; data=None
        if kind=='Primitive':
            key=json.dumps([n['primitive'],n.get('materialAssets',{}),n.get('materialUvOverrides',{})],sort_keys=True)
            if key not in meshes: meshes[key]=mesh_for(n)
            data=meshes[key]
        o=bpy.data.objects.new(n['name'],data); objs[n['persistentId']]=o
        group='Hidden and deleted' if n.get('deleted') or not n.get('visible',True) else 'Geometry' if data else 'Lights and probes' if kind in ('Light','ReflectionProbe') else 'Hierarchy'; groups[group].objects.link(o)
        o['olympus_id']=n['persistentId']; o['olympus_kind']=kind; o['olympus_node']=json.dumps(n,ensure_ascii=False); o['olympus_proxy']=kind!='Primitive' or n.get('primitive',{}).get('kind')=='Capsule'
        if data:
            key=json.dumps([n['primitive'].get('material',{}),n.get('materialAssets',{}),n.get('materialUvOverrides',{})],sort_keys=True)
            if key not in mats: mats[key]=pbr_material(n,self.asset_root,self.images,self.missing)
            if not data.materials: data.materials.append(mats[key])
        else: o.empty_display_type='PLAIN_AXES'; o.empty_display_size=.15
        o.hide_render=bool(n.get('deleted') or not n.get('visible',True)); o.hide_viewport=o.hide_render
        if n.get('locked') or n.get('components') and kind!='Primitive': o.hide_select=True
    def transform(self,n):
        objs=self.objs
        o=objs[n['persistentId']]; parent=n.get('parentPersistentId');
        if parent: o.parent=objs[parent]; o.matrix_parent_inverse=Matrix.Identity(4)
        o.location=C@vec(n['position']); q=n['rotation']; o.rotation_mode='QUATERNION'; o.rotation_quaternion=(C@Quaternion((q['w'],q['x'],q['y'],q['z'])).to_matrix()@C.transposed()).to_quaternion(); s=vec(n['scale'],1); o.scale=(s.x,s.z,s.y)
    def modal(self,context,event):
        if event.type=='ESC': self.finish(context,False,'Cancelled by user'); return {'CANCELLED'}
        if event.type!='TIMER': return {'RUNNING_MODAL'}
        try:
            total=len(self.nodes); start=time.monotonic(); count=0
            while self.index<total and count<50 and time.monotonic()-start<0.035:
                n=self.nodes[self.index]; self.last=n['name']; (self.create if self.phase==0 else self.transform)(n); self.index+=1; count+=1
            done=self.phase*total+self.index; self.status=f'{"Objects" if self.phase==0 else "Transforms"} {self.index}/{total} | {100*done/max(1,2*total):.1f}%'
            self.wm.progress_update(done)
            log(f'{self.status} | {time.monotonic()-self.started:.1f}s | {getattr(self,"last", "-")}')
            for area in context.screen.areas:
                if area.type=='VIEW_3D': area.tag_redraw()
            if self.index==total:
                if self.phase==0: self.phase=1; self.index=0
                else:
                    log('Writing compressed source snapshot'); self.snapshot=bpy.data.texts.new('Olympus source snapshot'); encoded=base64.b64encode(zlib.compress(self.raw,1)).decode('ascii'); self.snapshot.write('\n'.join(encoded[i:i+120] for i in range(0,len(encoded),120))); self.root['olympus_snapshot']=self.snapshot.name; del self.root['olympus_snapshot_pending']; log('Snapshot ready'); context.scene.unit_settings.system='METRIC'; context.scene.unit_settings.scale_length=1
                    log(f'PBR materials {len(self.mats)} | images {len(self.images)} | missing {len(self.missing)}'); [log('Missing asset: '+str(x)) for x in sorted(self.missing)]; self.finish(context,True,'Import complete'); return {'FINISHED'}
            return {'RUNNING_MODAL'}
        except Exception:
            self.finish(context,False,traceback.format_exc()); return {'CANCELLED'}
    def finish(self,context,success,message):
        global ACTIVE
        try:
            if not success:
                for o in self.objs.values(): bpy.data.objects.remove(o,do_unlink=True)
                for g in self.groups.values(): bpy.data.collections.remove(g)
                if self.root is not None: bpy.data.collections.remove(self.root)
                if self.snapshot is not None: bpy.data.texts.remove(self.snapshot)
                for m in self.meshes.values():
                    if not m.users: bpy.data.meshes.remove(m)
                for m in self.mats.values():
                    if not m.users: bpy.data.materials.remove(m)
        finally:
            if self.timer is not None: self.wm.event_timer_remove(self.timer)
            if self.progress: self.wm.progress_end()
            if self.undo is not None: self.prefs.use_global_undo=self.undo
            ACTIVE=None
        if success: remember_scene(self.filepath)
        try: log(('OK ' if success else 'STOP ')+message)
        except OSError: print(message,flush=True)
        self.report({'INFO'} if success else {'WARNING'},message.splitlines()[-1])
    def cancel(self,context):
        if ACTIVE is self: self.finish(context,False,'Cancelled')

# Viewport-only tools; never modify the source scene or object transforms.
def imported(context):
    return [o for o in context.view_layer.objects if 'olympus_id' in o]
def category(o):
    n=o.name.lower()
    if any(k in n for k in ('ceiling','roof','plafond','toiture')): return 'ROOF'
    if 'backoffice' in n or 'yoyo_window' in n: return 'OFFICE'
    if any(k in n for k in ('stockroom','stockb','reserve')): return 'STOCK'
    if any(k in n for k in ('wall','floor','plinth','skirting','trim','mullion','window','door')): return 'ARCH'
    if any(k in n for k in ('backlot','road','sidewalk','parking','fence','gate')): return 'OUTSIDE'
    return 'OTHER'
ARCH_HELP = {'CLEAN': ('Nettoyer la vue', 'HIDE_OFF', 'Masque les lignes de parenté et les repères auxiliaires dans cette vue.', 'Examiner les rayons sans lignes pointillées. Ne supprime aucun objet.'), 'ROOF': ('Masquer toit / plafonds', 'HIDE_ON', 'Masque les objets de toiture et plafond reconnus par leur nom.', 'Passer en vue de dessus (pavé 7) pour agrandir le bureau.'), 'RESTORE': ('Restaurer la visibilité', 'LOOP_BACK', 'Rétablit la visibilité enregistrée par le bouton de masquage du toit.', 'Réafficher le plafond après avoir déplacé les cloisons.'), 'OFFICE': ('Sélection bureau YoYo', 'HOME', 'Sélectionne les objets visibles classés comme backoffice par leur nom.', 'Repérer la cloison et la fenêtre avant de modifier le bureau.'), 'STOCK': ('Sélection réserve', 'PACKAGE', 'Sélectionne les objets visibles identifiés comme réserve.', 'Repérer les murs de stockage avant de déplacer une étagère.'), 'ARCH': ('Sélection architecture', 'MESH_CUBE', 'Sélectionne les objets visibles classés comme architecture par leur nom.', 'Repérer les murs et sols ; affiner la sélection avant tout déplacement.'), 'OUTSIDE': ('Sélection extérieur', 'WORLD', 'Sélectionne les objets visibles classés comme extérieur.', 'Repérer les trottoirs et clôtures avant une extension du bâtiment.'), 'SNAP': ('Accrochage aux sommets', 'SNAP_VERTEX', 'Active l’accrochage aux sommets dans les réglages de transformation.', 'Déplacer un mur avec G vers un sommet voisin pour faciliter un raccord précis. Shift + Tab désactive l’accrochage.')}

class OLYMPUS_OT_arch(bpy.types.Operator):
    bl_idname='olympus.arch_tool'; bl_label='Architecture'; bl_options={'REGISTER','UNDO'}
    bl_description = "Outils de visualisation et de sélection architecturale"
    action:StringProperty()
    @classmethod
    def description(cls, context, properties):
        entry=ARCH_HELP.get(properties.action)
        return entry[2]+"\nExemple : "+entry[3] if entry else cls.bl_description
    def execute(self,context):
        if ACTIVE is not None: return {'CANCELLED'}
        objects=imported(context); action=self.action
        if action=='CLEAN':
            context.space_data.overlay.show_relationship_lines=False
            context.space_data.overlay.show_extras=False
        elif action=='SNAP':
            t=context.scene.tool_settings; t.use_snap=True; t.snap_elements={'VERTEX'}
        elif action=='RESTORE':
            for o in objects:
                if 'olympus_arch_hidden' in o:
                    o.hide_set(bool(o['olympus_arch_hidden'])); del o['olympus_arch_hidden']
        elif action=='ROOF':
            targets=[o for o in objects if category(o)=='ROOF' and not o.hide_viewport]
            for o in targets:
                if 'olympus_arch_hidden' not in o: o['olympus_arch_hidden']=o.hide_get()
                o.hide_set(True)
            self.report({'INFO'},f'{len(targets)} objets de toiture/plafond masques')
        elif action in {'OFFICE','STOCK','ARCH','OUTSIDE'}:
            targets=[o for o in objects if category(o)==action and not o.hide_viewport and not o.hide_get() and not o.hide_select]
            for o in context.selected_objects: o.select_set(False)
            for o in targets: o.select_set(True)
            if targets: context.view_layer.objects.active=targets[0]
            self.report({'INFO'},f'{len(targets)} objets selectionnes (filtre par nom)')
        return {'FINISHED'}


class OLYMPUS_OT_duplicate(bpy.types.Operator):
    bl_idname='olympus.duplicate_static'; bl_label='Dupliquer une primitive Olympus'; bl_options={'REGISTER','UNDO'}
    bl_description='Duplique une primitive statique sans composants. Exemple : sélectionner un panneau décoratif, cliquer ici puis G pour le déplacer. Le matériau natif est conservé.'
    def execute(self, context):
        try:
            o=context.active_object
            if not o or not o.get('olympus_node') or o.type!='MESH': raise ValueError('Sélectionner une primitive Olympus')
            n=json.loads(o['olympus_node'])
            if n['kind']!='Primitive' or n.get('mobility')!='Static' or n.get('locked') or n.get('deleted') or n.get('components') or o.children or o.get('olympus_proxy'): raise ValueError('Primitive protégée ou avec collision')
            roots=[c for c in context.scene.collection.children if c.get('olympus_snapshot')]
            if len(roots)!=1 or o not in roots[0].all_objects: raise ValueError('Sélection hors scène Olympus')
            clone=o.copy(); clone.data=o.data.copy(); clone.parent=None; clone.matrix_world=o.matrix_world.copy(); clone['olympus_template']=o.get('olympus_template',n['persistentId']); clone['olympus_id']=uuid.uuid4().hex; clone.name=o.name+'_Copie'; roots[0].objects.link(clone)
            for x in context.selected_objects: x.select_set(False)
            clone.select_set(True); context.view_layer.objects.active=clone
            return {'FINISHED'}
        except Exception as e: self.report({'ERROR'},str(e)); return {'CANCELLED'}


def collider_editable(n):
    return n.get('kind')=='Primitive' and n.get('mobility')=='Static' and not n.get('locked') and not n.get('deleted') and not n.get('parentPersistentId') and all(c.get('type')=='physics.collider' and c.get('data',{}).get('shape')=='Box' and not c.get('data',{}).get('sensor') for c in n.get('components',[])) and len(n.get('components',[]))<=1

class OLYMPUS_OT_collider_edit(bpy.types.Operator):
    bl_idname='olympus.collider_edit'; bl_label='Modifier la collision Box'; bl_options={'REGISTER','UNDO'}
    bl_description='Ajuste ou ajoute une boîte de collision centrée. Exemple : ajuster la largeur d’un meuble. Dimensions locales avant échelle, en mètres, axes Blender.'
    dimensions: bpy.props.FloatVectorProperty(name='Dimensions locales XYZ (m)',size=3,min=.001,default=(1,1,1),subtype='XYZ')
    def invoke(self,context,event):
        try:
            o=context.active_object; n=json.loads(o['olympus_node'])
            if not collider_editable(n) or o.children or o.get('olympus_template'): raise ValueError('Objet non compatible')
            ds=json.loads(o['olympus_collider_edit']) if 'olympus_collider_edit' in o else [c['data'] for c in n.get('components',[])]
            if ds: x,y,z=ds[0]['size']; self.dimensions=(x,z,y)
            else: self.dimensions=tuple(max(.001,max(v.co[i] for v in o.data.vertices)-min(v.co[i] for v in o.data.vertices)) for i in range(3))
            return context.window_manager.invoke_props_dialog(self)
        except Exception as e: self.report({'ERROR'},str(e)); return {'CANCELLED'}
    def execute(self,context):
        try:
            o=context.active_object; n=json.loads(o['olympus_node'])
            if not collider_editable(n) or o.children or o.get('olympus_template'): raise ValueError('Objet non compatible')
            d=copy.deepcopy(n['components'][0]['data']) if n.get('components') else {'shape':'Box','radius':.5,'height':2,'friction':.8,'restitution':0,'sensor':False}
            x,y,z=self.dimensions; d['size']=[x,z,y]
            o['olympus_collider_edit']=json.dumps([d]); context.scene.olympus_collision_show=True; collision_redraw(self,context); return {'FINISHED'}
        except Exception as e: self.report({'ERROR'},str(e)); return {'CANCELLED'}

class OLYMPUS_OT_collider_reset(bpy.types.Operator):
    bl_idname='olympus.collider_reset'; bl_label='Annuler la modification de collision'; bl_options={'REGISTER','UNDO'}
    bl_description='Restaure la collision du snapshot original, sans modifier le mesh.'
    def execute(self,context):
        b=l.box(); b.label(text='Assets personnalisés (préparation)',icon='MESH_DATA'); b.prop(context.scene,'olympus_asset_kind'); b.operator('olympus.stage_mesh',icon='EXPORT'); b.label(text='GLB candidat, sans insertion native')
        o=context.active_object
        if o and 'olympus_collider_edit' in o: del o['olympus_collider_edit']
        collision_redraw(self,context); return {'FINISHED'}

class OLYMPUS_OT_export(bpy.types.Operator):
    bl_idname='olympus.export_candidate'; bl_label='Exporter une scène candidate'
    bl_description='Exporte les transformations et suppressions statiques compatibles sans écraser Main.scene. Exemple : supprimer un boîtier décoratif du portail. Les objets référencés ou interactifs sont protégés.'
    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)
    def execute(self, context):
        try:
            if ACTIVE is not None: raise ValueError('Import en cours')
            roots=[c for c in context.scene.collection.children if c.get('olympus_snapshot')]
            if len(roots)!=1: raise ValueError('Une seule scène Olympus importée est nécessaire')
            root=roots[0]; source=Path(root['olympus_source']); raw=zlib.decompress(base64.b64decode(bpy.data.texts[root['olympus_snapshot']].as_string()))
            digest=hashlib.sha256(raw).hexdigest()
            if digest!=root['olympus_sha256'] or hashlib.sha256(source.read_bytes()).hexdigest()!=digest: raise ValueError('Source modifiée depuis import : réimporter avant export')
            doc=json.loads(raw.decode('utf-8-sig')); nodes={n['persistentId']:n for n in doc['nodes']}; objects={}; additions=[]
            for o in context.scene.objects:
                ident=o.get('olympus_id')
                if not ident and o not in root.all_objects: continue
                if not ident or ident in objects: raise ValueError('Objet nouveau non enregistré ou identifiant dupliqué : '+o.name)
                if ident not in nodes:
                    template=nodes.get(o.get('olympus_template'))
                    if not template or template['kind']!='Primitive' or template.get('mobility')!='Static' or template.get('locked') or template.get('deleted') or template.get('components') or o.parent or o.children or o.get('olympus_proxy'): raise ValueError('Nouvelle primitive non compatible : '+o.name)
                    if len(ident)!=32 or any(c not in '0123456789abcdef' for c in ident): raise ValueError('ID invalide')
                    n=copy.deepcopy(template); n.pop('parentPersistentId',None); n['persistentId']=ident; n['name']=o.name; n['logicalIndex']=-1; n['sourceLogicalIndex']=-1; n['siblingIndex']=max(x.get('siblingIndex',-1) for x in nodes.values())+1
                    nodes[ident]=n; doc['nodes'].append(n); additions.append(o.name+' | '+ident)
                objects[ident]=o
            missing=set(nodes)-set(objects); removed=[]
            # Keep tombstones and all persistent references intact.
            for ident in sorted(missing):
                n=nodes[ident]
                if n.get('deleted'): continue
                if n['kind']!='Primitive' or n.get('mobility')!='Static' or n.get('locked') or n.get('components') or any(x.get('parentPersistentId')==ident for x in nodes.values()):
                    raise ValueError('Suppression protégée : '+n['name'])
                def references(value):
                    if isinstance(value,dict): return any(references(v) for v in value.values())
                    if isinstance(value,list): return any(references(v) for v in value)
                    return isinstance(value,str) and ident in value
                if any(references(x) for x in doc['nodes'] if x['persistentId']!=ident) or references({k:v for k,v in doc.items() if k!='nodes'}):
                    raise ValueError('Suppression référencée : '+n['name'])
                n['deleted']=True; n['visible']=False; removed.append(n['name']+' | '+ident)
            log('EXPORT validation | suppressions '+str(len(removed))+' | '+', '.join(removed))
            changed=[]; blocked=[]; collider_changes=[]; inv=C.transposed()
            for ident,n in nodes.items():
                if ident in missing: continue
                o=objects[ident]; parent=n.get('parentPersistentId'); actual=o.parent.get('olympus_id') if o.parent else None
                if actual!=parent or (o.parent and o.parent!=objects.get(parent)): raise ValueError('Parent modifié : '+o.name)
                p=C@vec(n['position']); q=n['rotation']; r=(C@Quaternion((q['w'],q['x'],q['y'],q['z'])).to_matrix()@inv).to_quaternion(); sc=vec(n['scale'],1); scale=Vector((sc.x,sc.z,sc.y))
                expected=Matrix.LocRotScale(p,r,scale); current=o.matrix_basis
                if 'olympus_collider_edit' in o:
                    if not collider_editable(n) or o.children or o.get('olympus_template'): raise ValueError('Collision protégée : '+o.name)
                    ds=json.loads(o['olympus_collider_edit']); d=ds[0]
                    if len(ds)!=1 or d.get('shape')!='Box' or d.get('sensor') or len(d['size'])!=3 or not all(math.isfinite(v) and v>0 for v in d['size']): raise ValueError('Collision invalide : '+o.name)
                    original=n.get('components',[])
                    comp=copy.deepcopy(original[0]) if original else {'type':'physics.collider','enabled':True}
                    comp['data']=d
                    if original!=[comp]: n['components']=[comp]; collider_changes.append(o.name)
                if not o.get('olympus_template') and max(abs(current[i][j]-expected[i][j]) for i in range(4) for j in range(4))<0.00001: continue
                if n['kind']!='Primitive' or n.get('mobility')!='Static' or n.get('locked') or n.get('deleted') or o.get('olympus_proxy') or o.children or parent or any(c.get('type')!='physics.collider' for c in n.get('components',[])):
                    blocked.append(o.name); continue
                loc,rot,sz=current.decompose()
                if any(not math.isfinite(v) for row in current for v in row) or min(sz)<=0 or current.to_3x3().determinant()<=0 or max(abs(current[i][j]-Matrix.LocRotScale(loc,rot,sz)[i][j]) for i in range(4) for j in range(4))>0.00001:
                    blocked.append(o.name); continue
                if n.get('components') and (sz-scale).length>0.00001: blocked.append(o.name+' (échelle avec collision)'); continue
                pos=inv@loc; qr=(inv@rot.to_matrix()@C).to_quaternion()
                n['position']=dict(zip('xyz',pos)); n['rotation']={'x':qr.x,'y':qr.y,'z':qr.z,'w':qr.w}; n['scale']=dict(zip('xyz',(sz.x,sz.z,sz.y))); changed.append(o.name)
            if blocked: raise ValueError('Transformations non prises en charge : '+', '.join(blocked[:10]))
            if not changed and not removed and not additions and not collider_changes: self.report({'INFO'},'Aucune transformation compatible modifiée'); return {'FINISHED'}
            dest=source.parent/'OlympusBridgeExports'/time.strftime('%Y%m%d-%H%M%S'); dest.mkdir(parents=True,exist_ok=False)
            candidate=dest/'Main.scene'; candidate.write_bytes(json.dumps(doc,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode('utf-8'))
            (dest/'Original.sha256').write_text(digest,encoding='ascii'); (dest/'Candidate.sha256').write_text(hashlib.sha256(candidate.read_bytes()).hexdigest(),encoding='ascii')
            (dest/'Rapport.txt').write_text('Transformations exportées : '+str(len(changed))+'\n'+'\n'.join(changed)+'\nSuppressions : '+str(len(removed))+'\n'+'\n'.join(removed)+'\nCréations : '+str(len(additions))+'\n'+'\n'.join(additions)+'\nCollisions modifiées : '+str(len(collider_changes))+'\n'+'\n'.join(collider_changes)+'\nMeshes, matériaux et visibilité Blender non exportés.',encoding='utf-8')
            log('EXPORT '+str(dest)+' | '+str(len(changed))+' transformations'); self.report({'INFO'},f'{len(changed)} transformations exportées : {dest}'); return {'FINISHED'}
        except Exception as e:
            log('EXPORT STOP '+traceback.format_exc()); self.report({'ERROR'},str(e)); return {'CANCELLED'}

# Collision overlay: viewport only, no scene objects or exported data.
import gpu
from gpu_extras.batch import batch_for_shader
from bpy.props import FloatProperty
_COLLISION_HANDLE = None
_COLLISION_CACHE = {}

def collision_nodes(root):
    key=root.get('olympus_sha256','')
    if key not in _COLLISION_CACHE:
        raw=zlib.decompress(base64.b64decode(bpy.data.texts[root['olympus_snapshot']].as_string()))
        _COLLISION_CACHE[key]={n['persistentId']: [c['data'] for c in n.get('components',[]) if c.get('type')=='physics.collider' and c.get('enabled',True)] for n in json.loads(raw.decode('utf-8-sig'))['nodes'] if not n.get('deleted')}
    return _COLLISION_CACHE[key]

def collision_boxes(d, scale):
    shape=d.get('shape'); size=Vector(d.get('size',[1,1,1])); size=Vector(tuple(abs(a*b) for a,b in zip(size,scale)))
    if min(size)<=0: return []
    x,y,z=size
    if shape=='Box': return [(Vector((0,0,0)),size)]
    if shape=='OpenBox':
        t=min(.008,min(size)*.1); h=y-t
        return [(Vector((0,-h/2,0)),Vector((x,t,z))), (Vector((-(x-t)/2,t/2,0)),Vector((t,h,z))), (Vector(((x-t)/2,t/2,0)),Vector((t,h,z))), (Vector((0,t/2,-(z-t)/2)),Vector((x-2*t,h,t))), (Vector((0,t/2,(z-t)/2)),Vector((x-2*t,h,t)))]
    return []

def collision_draw():
    ctx=bpy.context; scene=ctx.scene
    if not scene or not scene.olympus_collision_show: return
    roots=[c for c in scene.collection.children if c.get('olympus_snapshot')]
    if len(roots)!=1: return
    try:
        nodes=collision_nodes(roots[0]); groups={False:([],[]),True:([],[])}
        faces=((0,1,2,3),(4,7,6,5),(0,4,5,1),(1,5,6,2),(2,6,7,3),(3,7,4,0)); edges=((0,1),(1,2),(2,3),(3,0),(4,5),(5,6),(6,7),(7,4),(0,4),(1,5),(2,6),(3,7))
        for o in ctx.view_layer.objects:
            ds=json.loads(o['olympus_collider_edit']) if 'olympus_collider_edit' in o else nodes.get(o.get('olympus_id'),[])
            if not ds or o.hide_viewport or not o.visible_get() or (scene.olympus_collision_selected and not o.select_get()): continue
            loc,rot,sc=o.matrix_world.decompose(); native_scale=(sc.x,sc.z,sc.y)
            for d in ds:
                tris,lines=groups[bool(d.get('sensor'))]
                for center,size in collision_boxes(d,native_scale):
                    x,y,z=size*.5
                    v=[loc+rot@(C@(center+Vector(p))) for p in [(-x,-y,-z),(x,-y,-z),(x,y,-z),(-x,y,-z),(-x,-y,z),(x,-y,z),(x,y,z),(-x,y,z)]]
                    for a,b,c,e in faces: tris.extend((v[a],v[b],v[c],v[a],v[c],v[e]))
                    for a,b in edges: lines.extend((v[a],v[b]))
        shader=gpu.shader.from_builtin('UNIFORM_COLOR'); gpu.state.blend_set('ALPHA'); gpu.state.depth_test_set('NONE' if scene.olympus_collision_xray else 'LESS_EQUAL'); gpu.state.depth_mask_set(False)
        for sensor,(tris,lines) in groups.items():
            rgb=(.15,1,.25) if sensor else (1,.08,.08)
            shader.bind()
            if tris and not scene.olympus_collision_wire:
                shader.uniform_float('color',(*rgb,scene.olympus_collision_opacity)); batch_for_shader(shader,'TRIS',{'pos':tris}).draw(shader)
            if lines:
                shader.uniform_float('color',(*rgb,.85)); batch_for_shader(shader,'LINES',{'pos':lines}).draw(shader)
    except Exception as e:
        scene.olympus_collision_show=False; log('COLLISION STOP '+str(e))
    finally:
        gpu.state.depth_mask_set(True); gpu.state.depth_test_set('NONE'); gpu.state.blend_set('NONE')

def collision_redraw(self,context):
    for w in context.window_manager.windows:
        for a in w.screen.areas:
            if a.type=='VIEW_3D': a.tag_redraw()

class OLYMPUS_OT_collision_toggle(bpy.types.Operator):
    bl_idname='olympus.collision_toggle'; bl_label='Afficher / masquer les collisions'; bl_description='Affiche les colliders natifs en rouge transparent. Exemple : vérifier le passage entre deux rayons. Aucun objet ajouté à la scène'
    def execute(self,context):
        roots=[c for c in context.scene.collection.children if c.get('olympus_snapshot')]
        if len(roots)!=1: self.report({'WARNING'},'Importer une seule scène Olympus'); return {'CANCELLED'}
        context.scene.olympus_collision_show=not context.scene.olympus_collision_show
        if context.scene.olympus_collision_show:
            nodes=collision_nodes(roots[0]); shapes=[d.get('shape') for ds in nodes.values() for d in ds]; unsupported=sorted(set(shapes)-{'Box','OpenBox'}); log(f'COLLISION | {len(shapes)} colliders | formes non prises en charge : {unsupported}')
            if unsupported: self.report({'WARNING'},'Formes non affichées : '+', '.join(unsupported))
        collision_redraw(self,context); return {'FINISHED'}

# Collection tools: never change native IDs, parentage or transforms.
def collection_path(o):
    try: n=json.loads(o.get('olympus_node','{}'))
    except ValueError: n={}
    name=n.get('name',o.name).lower()
    if n.get('deleted') or not n.get('visible',True): return ('08 - Masqués et supprimés',)
    chain=[name]; p=o.parent
    while p:
        chain.append(p.name.lower()); p=p.parent
    for prefix,label,zone in [('pallet01','Palette','04 - Props'),('jack01','Transpalette','04 - Props'),('shelf01','Rayonnage 01','02 - Surface de vente'),('carton_','Cartons','04 - Props'),('gate_','Portail','05 - Extérieur'),('backlot02_','Portail arrière','05 - Extérieur'),('backoffice_yoyo','Bureau de YoYo','03 - Backoffice')]:
        if any(s.startswith(prefix) for s in chain): return (zone,label)
    if name.startswith('backlot_'): return ('05 - Extérieur','Cour arrière')
    if name.startswith('backoffice'): return ('03 - Backoffice','Architecture')
    if n.get('kind') in ('Light','ReflectionProbe'): return ('06 - Éclairage',)
    if name.startswith(('wall_','ceiling_','floor_','roof_')): return ('01 - Architecture',)
    if name.startswith(('caisse','checkout')): return ('02 - Surface de vente','Caisses')
    if name.startswith(('player','marketmanager','customer','[runtime]','exitpoint','yoyo_')): return ('07 - Gameplay',)
    return ('09 - À classer',)

def managed_child(parent,label):
    for c in parent.children:
        if c.get('olympus_group_label')==label: return c
    c=bpy.data.collections.new(label); c['olympus_group_label']=label; parent.children.link(c); return c

class OLYMPUS_OT_collections(bpy.types.Operator):
    bl_idname='olympus.organize_collections'; bl_label='Organiser les collections'; bl_description='Classe les objets importés par famille. Exemple : regrouper toutes les planches et blocs de la palette. Ne change ni les parents ni les identifiants.'; bl_options={'REGISTER','UNDO'}
    def execute(self,context):
        roots=[c for c in context.scene.collection.children if c.get('olympus_snapshot')]
        if len(roots)!=1: self.report({'WARNING'},'Une scène Olympus requise'); return {'CANCELLED'}
        root=roots[0]; old=[c for c in root.children if c.name.split('.')[0] in ('Geometry','Hierarchy','Lights and probes','Hidden and deleted') and not c.children]; count=0
        for o in list(root.all_objects):
            if not o.get('olympus_id') or not any(c in old for c in o.users_collection): continue
            dest=root
            for label in collection_path(o): dest=managed_child(dest,label)
            if o.name not in dest.objects: dest.objects.link(o)
            for c in list(o.users_collection):
                if c in old: c.objects.unlink(o)
            count+=1
        log(f'COLLECTIONS | {count} objets classés'); self.report({'INFO'},f'{count} objets classés'); return {'FINISHED'}

def chosen_collection(context):
    c=context.scene.olympus_edit_collection
    if c and c.name in bpy.data.collections: return c
    o=context.active_object
    if o:
        for c in o.users_collection:
            if c.get('olympus_group_label'): return c
    return context.collection

class OLYMPUS_OT_collection_view(bpy.types.Operator):
    bl_idname='olympus.collection_view'; bl_label='Édition de collection'; bl_options={'REGISTER','UNDO'}
    action:StringProperty()
    @classmethod
    def description(cls,context,properties):
        return {'ISOLATE':'Isole la collection dans cette vue 3D. Exemple : éditer la palette seule.','RESTORE':'Quitte la vue locale et retrouve la visibilité précédente.','FRAME':'Cadre les objets visibles de la collection.','SELECT':'Sélectionne les objets visibles et sélectionnables de la collection.'}.get(properties.action,'Outil de collection')
    def execute(self,context):
        if context.mode!='OBJECT': self.report({'WARNING'},'Passer en mode Objet'); return {'CANCELLED'}
        space=context.space_data
        if self.action=='RESTORE':
            if space.local_view: bpy.ops.view3d.localview(frame_selected=False)
            return {'FINISHED'}
        c=chosen_collection(context)
        if not c: return {'CANCELLED'}
        if self.action=='ISOLATE' and space.local_view: bpy.ops.view3d.localview(frame_selected=False)
        targets=[o for o in c.all_objects if o.name in context.view_layer.objects and o.visible_get() and not o.hide_select]
        if not targets: self.report({'WARNING'},'Aucun objet visible et sélectionnable'); return {'CANCELLED'}
        for o in context.selected_objects: o.select_set(False)
        for o in targets: o.select_set(True)
        context.view_layer.objects.active=targets[0]
        region=next((r for r in context.area.regions if r.type=='WINDOW'),None)
        if region:
            with context.temp_override(region=region):
                if self.action=='ISOLATE': bpy.ops.view3d.localview(frame_selected=True)
                elif self.action=='FRAME': bpy.ops.view3d.view_selected(use_all_regions=False)
        return {'FINISHED'}

class OLYMPUS_OT_prop_collection(bpy.types.Operator):
    bl_idname='olympus.prop_collection'; bl_label='Créer une collection de prop'; bl_description='Regroupe les objets sélectionnés dans une collection de prop sans modifier leurs parents.'; bl_options={'REGISTER','UNDO'}
    name:StringProperty(name='Nom',default='Nouveau prop')
    def invoke(self,context,event): return context.window_manager.invoke_props_dialog(self)
    def execute(self,context):
        roots=[c for c in context.scene.collection.children if c.get('olympus_snapshot')]
        if len(roots)!=1 or not context.selected_objects or not self.name.strip(): return {'CANCELLED'}
        root=roots[0]; dest=managed_child(managed_child(root,'04 - Props'),self.name.strip()); descendants=set(root.children_recursive)
        for o in list(context.selected_objects):
            if o.name not in dest.objects: dest.objects.link(o)
            for c in list(o.users_collection):
                if c!=dest and c in descendants: c.objects.unlink(o)
        context.scene.olympus_edit_collection=dest; return {'FINISHED'}

class OLYMPUS_OT_stage_mesh(bpy.types.Operator):
    bl_idname='olympus.stage_mesh'; bl_label='Préparer les nouveaux meshes (GLB)'
    bl_description='Prépare les meshes Blender sélectionnés dans un dossier candidat, sans modifier la scène native. Exemple : sélectionner le nouveau portail puis exporter.'
    def execute(self, context):
        import uuid
        dest=None
        try:
            if context.mode!='OBJECT': raise ValueError('Passer en mode Objet')
            roots=[c for c in context.scene.collection.children if c.get('olympus_snapshot')]
            if len(roots)!=1: raise ValueError('Une seule scène Olympus importée est nécessaire')
            root=roots[0]; source=Path(root['olympus_source']); digest=hashlib.sha256(source.read_bytes()).hexdigest()
            if digest!=root['olympus_sha256']: raise ValueError('Source modifiée depuis import')
            selected=list(context.selected_objects)
            if not selected or any(o.type!='MESH' or o.get('olympus_id') or o.parent or o.children for o in selected): raise ValueError('Sélectionner uniquement de nouveaux meshes indépendants, sans ID Olympus')
            if any(not math.isfinite(v) for o in selected for row in o.matrix_world for v in row): raise ValueError('Transformation invalide')
            dest=source.parent/'OlympusBridgeAssets'/ (time.strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]); dest.mkdir(parents=True,exist_ok=False)
            target=dest/'Asset.glb'
            result=bpy.ops.export_scene.gltf(filepath=str(target),export_format='GLB',use_selection=True,export_apply=True,export_yup=True,export_animations=False,export_cameras=False,export_lights=False)
            if 'FINISHED' not in result or not target.is_file() or target.read_bytes()[:4]!=b'glTF': raise ValueError('Export GLB non terminé')
            manifest={'status':'staged_only','sourceScene':str(source),'sourceSha256':digest,'asset':'Asset.glb','sha256':hashlib.sha256(target.read_bytes()).hexdigest(),'classification':context.scene.olympus_asset_kind,'objects':[{'name':o.name,'matrixWorld':[list(row) for row in o.matrix_world]} for o in selected],'notes':'GLB avec transformations mondiales; aucune insertion native ni collision générée.'}
            (dest/'Manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
            log('ASSET STAGED '+str(dest)); self.report({'INFO'},'GLB candidat préparé : '+str(dest)); return {'FINISHED'}
        except Exception as e:
            if dest and dest.exists(): (dest/'FAILED.txt').write_text(str(e),encoding='utf-8')
            log('ASSET STOP '+traceback.format_exc()); self.report({'ERROR'},str(e)); return {'CANCELLED'}

class OLYMPUS_PT_panel(bpy.types.Panel):
    bl_label='Olympus Engine Bridge'; bl_idname='OLYMPUS_PT_bridge'; bl_space_type='VIEW_3D'; bl_region_type='UI'; bl_category='Olympus'
    def draw(self,context):
        l=self.layout; l.label(text='v0.7.0 | Architecture',icon='INFO')
        if ACTIVE is not None:
            l.label(text=ACTIVE.status); l.label(text='Échap pour annuler'); return
        path=last_scene(); b=l.box(); b.label(text='01  •  Scène source',icon='FILE')
        b.label(text=Path(path).name if path else 'Aucune scène sélectionnée')
        row=b.row(); row.enabled=Path(path).is_file(); row.operator_context='EXEC_DEFAULT'
        row.operator('olympus.import_scene',text='Importer la dernière scène',icon='IMPORT').filepath=path
        row=b.row(); row.operator_context='INVOKE_DEFAULT'; row.operator('olympus.import_scene',text='Parcourir…',icon='FILE_FOLDER').browse=True
        if not Path(path).is_file(): b.label(text='Scène introuvable',icon='ERROR')
        for title, actions in [('02  •  Visibilité',('CLEAN','ROOF','RESTORE')),('03  •  Sélection par zone',('OFFICE','STOCK','ARCH','OUTSIDE')),('04  •  Précision',('SNAP',))]:
            b=l.box(); b.label(text=title)
            for action in actions:
                label,icon,_,_=ARCH_HELP[action]; b.operator('olympus.arch_tool',text=label,icon=icon).action=action
        b=l.box(); b.label(text="Collisions natives",icon="SHADING_WIRE"); b.operator("olympus.collision_toggle",text="Masquer les collisions" if context.scene.olympus_collision_show else "Afficher les collisions"); b.prop(context.scene,"olympus_collision_opacity",slider=True); b.prop(context.scene,"olympus_collision_wire"); b.prop(context.scene,"olympus_collision_xray"); b.prop(context.scene,"olympus_collision_selected"); b.operator('olympus.collider_edit'); b.operator('olympus.collider_reset')
        b=l.box(); b.label(text='Collections et props',icon='OUTLINER_COLLECTION'); b.operator('olympus.organize_collections'); b.prop(context.scene,'olympus_edit_collection',text='Collection');
        for action,label,icon in [('ISOLATE','Isoler la collection','HIDE_OFF'),('RESTORE','Réafficher toute la scène','HIDE_OFF'),('FRAME','Cadrer la collection','VIEWZOOM'),('SELECT','Sélectionner le prop complet','RESTRICT_SELECT_OFF')]:
            b.operator('olympus.collection_view',text=label,icon=icon).action=action
        b.operator('olympus.prop_collection',icon='NEWFOLDER')
        b=l.box(); b.label(text='Assets personnalisés (préparation)',icon='MESH_DATA'); b.prop(context.scene,'olympus_asset_kind'); b.operator('olympus.stage_mesh',icon='EXPORT'); b.label(text='GLB candidat, sans insertion native')
        o=context.active_object
        if o and 'olympus_id' in o:
            b=l.box(); b.label(text='05  •  Objet actif',icon='OBJECT_DATA'); b.label(text=o.name)
            for label,values in [('Dimensions (m)',o.dimensions),('Position mondiale (m)',o.matrix_world.translation)]:
                b.label(text=label)
                for axis,value in zip('XYZ',values): b.label(text=f'{axis} : {value:.3f}')
            b.label(text='ID : '+o['olympus_id'][:16]); b.label(text='Proxy' if o.get('olympus_proxy') else 'Primitive')
        b=l.box(); b.label(text='06  •  Création',icon='MESH_CUBE'); b.operator('olympus.duplicate_static',icon='DUPLICATE'); b=l.box(); b.label(text='07  •  Export sécurisé',icon='EXPORT'); b.operator_context='INVOKE_DEFAULT'; b.operator('olympus.export_candidate',icon='EXPORT'); b.label(text='Transformations et suppressions sûres'); l.label(text='Source originale protégée',icon='LOCKED')

class OLYMPUS_PT_help(bpy.types.Panel):
    bl_label='Guide pratique • Exemples'; bl_idname='OLYMPUS_PT_help'; bl_space_type='VIEW_3D'; bl_region_type='UI'; bl_category='Olympus'; bl_parent_id='OLYMPUS_PT_bridge'; bl_options={'DEFAULT_CLOSED'}
    def draw(self,context):
        l=self.layout
        width=max(18,int(context.region.width/8)-5)
        def paragraph(layout,text):
            for line in textwrap.wrap(text,width=width): layout.label(text=line)
        b=l.box(); b.label(text='Importer une scène',icon='IMPORT'); paragraph(b,'Importer recharge le dernier fichier dans une nouvelle collection. Parcourir permet de changer de fichier. Utilisez une scène Blender vide pour éviter les doublons.')
        for label,icon,desc,example in ARCH_HELP.values():
            b=l.box(); b.label(text=label,icon=icon); paragraph(b,desc); b.label(text='Exemple',icon='INFO'); paragraph(b,example)
        b=l.box(); b.label(text='À savoir',icon='ERROR'); paragraph(b,'Les filtres par nom ne sont pas exhaustifs. Vérifiez la sélection avant de déplacer des objets. L’export candidat accepte les transformations statiques compatibles et les suppressions de primitives sans composants ni références. Les modifications de meshes et matériaux ne sont pas exportées.')

classes=(OLYMPUS_OT_stage_mesh,OLYMPUS_OT_collider_edit,OLYMPUS_OT_collider_reset,OLYMPUS_OT_collections,OLYMPUS_OT_collection_view,OLYMPUS_OT_prop_collection,OLYMPUS_OT_collision_toggle,OLYMPUS_OT_duplicate,OLYMPUS_OT_export,OLYMPUS_OT_import,OLYMPUS_OT_arch,OLYMPUS_PT_panel,OLYMPUS_PT_help)
def register():
    global _COLLISION_HANDLE
    for c in classes: bpy.utils.register_class(c)
    bpy.types.Scene.olympus_asset_kind=bpy.props.EnumProperty(name='Type prévu',items=[('STATIC','Prop statique',''),('ARCH','Architecture',''),('DECOR','Décoration',''),('INTERACTIVE','Interactif (à intégrer)','')],default='STATIC')
    bpy.types.Scene.olympus_edit_collection=bpy.props.PointerProperty(type=bpy.types.Collection)
    bpy.types.Scene.olympus_collision_show=BoolProperty(default=False,update=collision_redraw)
    bpy.types.Scene.olympus_collision_opacity=FloatProperty(name='Opacité',default=.15,min=.05,max=.8,subtype='FACTOR',update=collision_redraw)
    bpy.types.Scene.olympus_collision_wire=BoolProperty(name='Contours seuls',default=False,update=collision_redraw)
    bpy.types.Scene.olympus_collision_xray=BoolProperty(name='Voir à travers les objets',default=True,update=collision_redraw)
    bpy.types.Scene.olympus_collision_selected=BoolProperty(name='Sélection uniquement',default=False,update=collision_redraw)
    _COLLISION_HANDLE=bpy.types.SpaceView3D.draw_handler_add(collision_draw,(), 'WINDOW','POST_VIEW')
def unregister():
    global _COLLISION_HANDLE
    if _COLLISION_HANDLE is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_COLLISION_HANDLE,'WINDOW'); _COLLISION_HANDLE=None
    _COLLISION_CACHE.clear()
    del bpy.types.Scene.olympus_asset_kind
    del bpy.types.Scene.olympus_edit_collection
    for key in ('show','opacity','wire','xray','selected'): delattr(bpy.types.Scene,'olympus_collision_'+key)
    for c in reversed(classes): bpy.utils.unregister_class(c)
