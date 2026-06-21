import os
from datetime import datetime
from flask import Flask, request, jsonify, send_from_directory, render_template_string
from flask_cors import CORS
from config import Config
import csv
import io
from werkzeug.utils import secure_filename
from models import db, SKU, Location, Order, OrderItem, Wave, WaveItem, InventoryLog, AuditLog

app = Flask(__name__)
app.config.from_object(Config)
db.init_app(app)
CORS(app)

# ========== Utility Functions ==========
def current_time():
    return datetime.now()

def audit_log(action, entity, entity_id, detail, user='system', auto_commit=False):
    log = AuditLog(
        action=action,
        entity=entity,
        entity_id=entity_id,
        detail=str(detail),
        user=user,
        created_at=current_time()
    )
    db.session.add(log)
    if auto_commit:
        db.session.commit()

def inventory_log(sku_id, location_id, change_qty, log_type, ref_id, reason=''):
    log = InventoryLog(
        sku_id=sku_id,
        location_id=location_id,
        change_qty=change_qty,
        log_type=log_type,
        ref_id=ref_id,
        reason=reason,
        created_at=current_time()
    )
    db.session.add(log)

def error_response(message, status=400):
    return jsonify({'success': False, 'error': message}), status

def success_response(data=None, message=''):
    resp = {'success': True}
    if data is not None:
        resp['data'] = data
    if message:
        resp['message'] = message
    return jsonify(resp)

# ========== SKU Management ==========
@app.route('/api/sku', methods=['POST'])
def create_sku():
    data = request.get_json(force=True)
    sku_code = data.get('sku_code', '').strip()
    name = data.get('name', '').strip()
    description = data.get('description', '')
    if not sku_code:
        return error_response('SKU编码不能为空')
    if SKU.query.filter_by(sku_code=sku_code).first():
        return error_response('SKU编码已存在')
    sku = SKU(sku_code=sku_code, name=name or sku_code, description=description, created_at=current_time())
    db.session.add(sku)
    db.session.commit()
    audit_log('CREATE', 'SKU', sku.id, data)
    return success_response(sku.to_dict(), 'SKU创建成功')

@app.route('/api/sku', methods=['GET'])
def list_sku():
    skus = SKU.query.all()
    return success_response([s.to_dict() for s in skus])

@app.route('/api/sku/<int:sku_id>', methods=['PUT'])
def update_sku(sku_id):
    sku = SKU.query.get(sku_id)
    if not sku:
        return error_response('SKU不存在', 404)
    data = request.get_json(force=True)
    if 'name' in data:
        sku.name = data['name']
    if 'description' in data:
        sku.description = data['description']
    db.session.commit()
    audit_log('UPDATE', 'SKU', sku.id, data)
    return success_response(sku.to_dict(), 'SKU更新成功')

@app.route('/api/sku/<int:sku_id>', methods=['DELETE'])
def delete_sku(sku_id):
    sku = SKU.query.get(sku_id)
    if not sku:
        return error_response('SKU不存在', 404)
    if Location.query.filter_by(sku_id=sku_id).first():
        return error_response('该SKU有关联库位，无法删除')
    db.session.delete(sku)
    db.session.commit()
    audit_log('DELETE', 'SKU', sku_id, {})
    return success_response(message='SKU删除成功')

# ========== Location Management ==========
@app.route('/api/location', methods=['POST'])
def create_location():
    data = request.get_json(force=True)
    location_code = data.get('location_code', '').strip()
    sku_id = data.get('sku_id')
    available_qty = data.get('available_qty', 0)
    frozen = data.get('frozen', False)
    priority = data.get('priority', 100)
    if not location_code:
        return error_response('库位编码不能为空')
    if Location.query.filter_by(location_code=location_code).first():
        return error_response('库位编码已存在')
    if sku_id and not SKU.query.get(sku_id):
        return error_response('SKU不存在')
    if not isinstance(available_qty, int) or available_qty < 0:
        return error_response('可用量必须为非负整数')
    loc = Location(
        location_code=location_code,
        sku_id=sku_id,
        available_qty=available_qty,
        frozen=bool(frozen),
        priority=int(priority),
        created_at=current_time()
    )
    db.session.add(loc)
    db.session.commit()
    audit_log('CREATE', 'Location', loc.id, data)
    return success_response(loc.to_dict(), '库位创建成功')

@app.route('/api/location', methods=['GET'])
def list_location():
    locs = Location.query.all()
    return success_response([l.to_dict() for l in locs])

@app.route('/api/location/<int:location_id>', methods=['PUT'])
def update_location(location_id):
    loc = Location.query.get(location_id)
    if not loc:
        return error_response('库位不存在', 404)
    data = request.get_json(force=True)
    if 'sku_id' in data:
        if data['sku_id'] and not SKU.query.get(data['sku_id']):
            return error_response('SKU不存在')
        loc.sku_id = data['sku_id']
    if 'available_qty' in data:
        qty = data['available_qty']
        if not isinstance(qty, int) or qty < 0:
            return error_response('可用量必须为非负整数')
        if qty < loc.reserved_qty:
            return error_response(f'可用量不能小于预占量 {loc.reserved_qty}')
        loc.available_qty = qty
    if 'frozen' in data:
        frozen = bool(data['frozen'])
        if frozen and loc.reserved_qty > 0:
            return error_response(f'库位有预占库存 {loc.reserved_qty}，不可冻结')
        loc.frozen = frozen
    if 'priority' in data:
        loc.priority = int(data['priority'])
    db.session.commit()
    audit_log('UPDATE', 'Location', loc.id, data)
    return success_response(loc.to_dict(), '库位更新成功')

@app.route('/api/location/<int:location_id>', methods=['DELETE'])
def delete_location(location_id):
    loc = Location.query.get(location_id)
    if not loc:
        return error_response('库位不存在', 404)
    if WaveItem.query.filter_by(location_id=location_id).filter(WaveItem.status != 'cancelled').first():
        return error_response('该库位有关联波次行，无法删除')
    db.session.delete(loc)
    db.session.commit()
    audit_log('DELETE', 'Location', location_id, {})
    return success_response(message='库位删除成功')

# ========== Order Import ==========
@app.route('/api/order/import', methods=['POST'])
def import_orders():
    if 'file' not in request.files:
        return error_response('请上传CSV文件')
    file = request.files['file']
    if file.filename == '':
        return error_response('请选择文件')
    filename = secure_filename(file.filename)
    filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
    file.save(filepath)
    try:
        with open(filepath, 'r', encoding='utf-8-sig') as f:
            reader = csv.DictReader(f)
            required = {'order_no', 'sku_code', 'qty'}
            if not required.issubset(set(reader.fieldnames or [])):
                return error_response('CSV必须包含列: order_no, sku_code, qty')
            orders_created = {}
            order_items = []
            errors = []
            for idx, row in enumerate(reader, start=2):
                order_no = (row.get('order_no') or '').strip()
                sku_code = (row.get('sku_code') or '').strip()
                qty_str = (row.get('qty') or '').strip()
                if not order_no:
                    errors.append(f'第{idx}行: 订单号为空')
                    continue
                if not sku_code:
                    errors.append(f'第{idx}行: SKU编码为空')
                    continue
                try:
                    qty = int(qty_str)
                    if qty <= 0:
                        raise ValueError()
                except ValueError:
                    errors.append(f'第{idx}行: 数量非法 "{qty_str}"')
                    continue
                sku = SKU.query.filter_by(sku_code=sku_code).first()
                if not sku:
                    errors.append(f'第{idx}行: 未知SKU "{sku_code}"')
                    continue
                if order_no not in orders_created:
                    order = Order(order_no=order_no, status='pending', created_at=current_time())
                    db.session.add(order)
                    db.session.flush()
                    orders_created[order_no] = order.id
                order_items.append({
                    'order_id': orders_created[order_no],
                    'sku_id': sku.id,
                    'sku_code': sku_code,
                    'qty': qty
                })
            if errors:
                db.session.rollback()
                return error_response(errors)
            for item in order_items:
                oi = OrderItem(
                    order_id=item['order_id'],
                    sku_id=item['sku_id'],
                    qty=item['qty']
                )
                db.session.add(oi)
            db.session.commit()
            audit_log('IMPORT', 'Order', 0, {'filename': filename, 'order_count': len(orders_created), 'item_count': len(order_items)})
            return success_response({
                'order_count': len(orders_created),
                'item_count': len(order_items),
                'filename': filename
            }, f'导入成功: {len(orders_created)}个订单, {len(order_items)}个明细')
    except Exception as e:
        db.session.rollback()
        return error_response(f'导入失败: {str(e)}')

@app.route('/api/order', methods=['GET'])
def list_orders():
    status = request.args.get('status')
    query = Order.query
    if status:
        query = query.filter_by(status=status)
    orders = query.all()
    return success_response([o.to_dict() for o in orders])

# ========== Wave Generation ==========
def allocate_stock(sku_id, required_qty, exclude_location_ids=None, lock=False):
    exclude = exclude_location_ids or set()
    query = Location.query.filter_by(sku_id=sku_id, frozen=False)\
        .filter(Location.available_qty - Location.reserved_qty > 0)\
        .filter(~Location.id.in_(exclude))\
        .order_by(Location.priority.asc(), Location.id.asc())
    if lock:
        query = query.with_for_update()
    locs = query.all()
    allocations = []
    remaining = required_qty
    for loc in locs:
        if remaining <= 0:
            break
        free_qty = loc.available_qty - loc.reserved_qty
        if free_qty <= 0:
            continue
        take = min(free_qty, remaining)
        allocations.append({'location_id': loc.id, 'location_code': loc.location_code, 'qty': take})
        loc.reserved_qty += take
        remaining -= take
    return allocations, remaining

class WaveGenerationError(Exception):
    pass

@app.route('/api/wave/generate', methods=['POST'])
def generate_wave():
    data = request.get_json(force=True) or {}
    order_ids = data.get('order_ids', [])
    if not order_ids:
        pending_orders = Order.query.filter_by(status='pending').all()
        order_ids = [o.id for o in pending_orders]
    if not order_ids:
        return error_response('没有待处理的订单')
    wave = None
    wave_no = None
    wave_order_count = 0
    wave_items_count = 0
    try:
        with db.session.begin_nested():
            errors = []
            wave_items_data = []
            used_locations = set()
            total_sku_qty = {}
            for oid in order_ids:
                order = Order.query.get(oid)
                if not order:
                    errors.append(f'订单ID {oid} 不存在')
                    continue
                if order.status != 'pending':
                    errors.append(f'订单 {order.order_no} 状态为 {order.status}，不可生成波次')
                    continue
                for oi in order.items:
                    key = oi.sku_id
                    total_sku_qty[key] = total_sku_qty.get(key, 0) + oi.qty
            if errors:
                raise WaveGenerationError('|'.join(errors))
            for sku_id, total_qty in total_sku_qty.items():
                sku = SKU.query.get(sku_id)
                allocations, shorted = allocate_stock(sku_id, total_qty, used_locations, lock=True)
                if shorted > 0:
                    raise WaveGenerationError(f'SKU {sku.sku_code if sku else sku_id} 库存不足，缺 {shorted} 件')
                for alloc in allocations:
                    used_locations.add(alloc['location_id'])
                    wave_items_data.append({
                        'sku_id': sku_id,
                        'location_id': alloc['location_id'],
                        'location_code': alloc['location_code'],
                        'qty': alloc['qty']
                    })
            wave_no = 'W' + datetime.now().strftime('%Y%m%d%H%M%S%f')[:18]
            wave = Wave(wave_no=wave_no, status='in_progress', created_at=current_time())
            db.session.add(wave)
            db.session.flush()
            for wid in wave_items_data:
                wi = WaveItem(
                    wave_id=wave.id,
                    sku_id=wid['sku_id'],
                    location_id=wid['location_id'],
                    qty=wid['qty'],
                    picked_qty=0,
                    shorted_qty=0,
                    status='pending'
                )
                db.session.add(wi)
            wave_order_count = 0
            for oid in order_ids:
                order = Order.query.get(oid)
                if order:
                    order.status = 'in_wave'
                    order.wave_id = wave.id
                    wave_order_count += 1
            wave_items_count = len(wave_items_data)
        db.session.commit()
        audit_log('GENERATE', 'Wave', wave.id, {'wave_no': wave_no, 'order_count': wave_order_count, 'item_count': wave_items_count})
        db.session.commit()
        return success_response(wave.to_dict(), f'波次 {wave_no} 生成成功，含 {wave_order_count} 个订单, {wave_items_count} 个拣货行')
    except WaveGenerationError as e:
        db.session.rollback()
        errors = str(e).split('|') if '|' in str(e) else str(e)
        return error_response(errors)
    except Exception as e:
        db.session.rollback()
        return error_response(f'生成波次失败: {str(e)}')

@app.route('/api/wave', methods=['GET'])
def list_waves():
    waves = Wave.query.order_by(Wave.id.desc()).all()
    return success_response([w.to_dict() for w in waves])

@app.route('/api/wave/<int:wave_id>', methods=['GET'])
def get_wave(wave_id):
    wave = Wave.query.get(wave_id)
    if not wave:
        return error_response('波次不存在', 404)
    return success_response(wave.to_dict(include_items=True))

# ========== Picking Confirmation ==========
class PickingError(Exception):
    pass

@app.route('/api/wave/item/<int:item_id>/pick', methods=['POST'])
def confirm_pick(item_id):
    data = request.get_json(force=True) or {}
    picked_qty = data.get('picked_qty')
    shorted_reason = data.get('shorted_reason', '')
    wi = None
    shorted = 0
    try:
        with db.session.begin_nested():
            wi = WaveItem.query.filter_by(id=item_id).with_for_update().first()
            if not wi:
                raise PickingError('拣货行不存在')
            if wi.status == 'confirmed':
                raise PickingError('该拣货行已确认，不可重复操作')
            if wi.status == 'cancelled':
                raise PickingError('该拣货行已取消，不可操作')
            wave = Wave.query.get(wi.wave_id)
            if wave and wave.status == 'completed':
                raise PickingError('波次已完成，不可操作')
            if picked_qty is None:
                picked_qty = wi.qty
            if not isinstance(picked_qty, int) or picked_qty < 0:
                raise PickingError('拣货数量非法')
            if picked_qty > wi.qty:
                raise PickingError(f'拣货数量不能超过需求数量 {wi.qty}')
            shorted = wi.qty - picked_qty
            if shorted > 0 and not shorted_reason:
                raise PickingError('存在短拣，请填写短拣原因')
            loc = Location.query.filter_by(id=wi.location_id).with_for_update().first()
            if not loc:
                raise PickingError('库位不存在')
            if loc.frozen:
                raise PickingError('库位已冻结，不可拣货')
            need_pick = wi.qty - wi.picked_qty
            if picked_qty > need_pick:
                raise PickingError(f'该拣货行剩余需拣 {need_pick}，不可超拣')
            if loc.available_qty < picked_qty:
                raise PickingError(f'库位可用量 {loc.available_qty} 不足')
            if loc.reserved_qty < picked_qty:
                raise PickingError(f'库位预占量 {loc.reserved_qty} 不足，数据异常')
            loc.available_qty -= picked_qty
            loc.reserved_qty -= picked_qty
            wi.picked_qty += picked_qty
            wi.shorted_qty = shorted
            if shorted > 0:
                wi.status = 'partially_picked'
                wi.shorted_reason = shorted_reason
                if loc.reserved_qty >= shorted:
                    loc.reserved_qty -= shorted
            elif wi.picked_qty == wi.qty:
                wi.status = 'confirmed'
                wi.shorted_reason = None
            inventory_log(wi.sku_id, wi.location_id, -picked_qty, 'PICK', wi.id, shorted_reason if shorted > 0 else '')
            all_items = WaveItem.query.filter_by(wave_id=wi.wave_id).all()
            if all(wi.status in ('confirmed', 'partially_picked', 'cancelled') for wi in all_items):
                if any(wi.status == 'partially_picked' for wi in all_items):
                    wave.status = 'partially_completed'
                else:
                    wave.status = 'completed'
                    wave.completed_at = current_time()
                    for order in wave.orders:
                        order.status = 'completed'
        db.session.commit()
        audit_log('PICK', 'WaveItem', wi.id, {
            'wave_id': wi.wave_id,
            'picked_qty': picked_qty,
            'shorted_qty': shorted,
            'shorted_reason': shorted_reason,
            'location_id': wi.location_id,
            'sku_id': wi.sku_id
        })
        db.session.commit()
        return success_response(wi.to_dict(), '拣货确认成功')
    except PickingError as e:
        db.session.rollback()
        return error_response(str(e))
    except Exception as e:
        db.session.rollback()
        return error_response(f'拣货确认失败: {str(e)}')

class RollbackError(Exception):
    pass

@app.route('/api/wave/item/<int:item_id>/rollback', methods=['POST'])
def rollback_pick(item_id):
    data = request.get_json(force=True) or {}
    reason = data.get('reason', '')
    wi = None
    rollback_qty = 0
    try:
        with db.session.begin_nested():
            wi = WaveItem.query.filter_by(id=item_id).with_for_update().first()
            if not wi:
                raise RollbackError('拣货行不存在')
            if wi.status == 'pending':
                raise RollbackError('该拣货行尚未拣货，无需回滚')
            if wi.status == 'cancelled':
                raise RollbackError('该拣货行已取消')
            if wi.picked_qty <= 0:
                raise RollbackError('无可回滚的拣货数量')
            loc = Location.query.filter_by(id=wi.location_id).with_for_update().first()
            if not loc:
                raise RollbackError('库位不存在')
            rollback_qty = wi.picked_qty
            shorted_qty = wi.shorted_qty
            loc.available_qty += rollback_qty
            loc.reserved_qty += rollback_qty
            if shorted_qty > 0:
                loc.reserved_qty += shorted_qty
            inventory_log(wi.sku_id, wi.location_id, rollback_qty, 'ROLLBACK', wi.id, reason)
            wi.picked_qty = 0
            wi.shorted_qty = 0
            wi.shorted_reason = None
            wi.status = 'pending'
            wave = Wave.query.get(wi.wave_id)
            if wave and wave.status in ('completed', 'partially_completed'):
                wave.status = 'in_progress'
                wave.completed_at = None
                for order in wave.orders:
                    order.status = 'in_wave'
        db.session.commit()
        audit_log('ROLLBACK', 'WaveItem', wi.id, {
            'wave_id': wi.wave_id,
            'rollback_qty': rollback_qty,
            'reason': reason
        })
        db.session.commit()
        return success_response(wi.to_dict(), f'回滚成功，释放库存 {rollback_qty} 件')
    except RollbackError as e:
        db.session.rollback()
        return error_response(str(e))
    except Exception as e:
        db.session.rollback()
        return error_response(f'回滚失败: {str(e)}')

@app.route('/api/wave/<int:wave_id>/complete', methods=['POST'])
def complete_wave(wave_id):
    wave = Wave.query.get(wave_id)
    if not wave:
        return error_response('波次不存在', 404)
    if wave.status not in ('pending', 'in_progress', 'partially_completed'):
        return error_response(f'波次状态为 {wave.status}，不可标记完成')
    items = WaveItem.query.filter_by(wave_id=wave_id).all()
    if not items:
        return error_response('波次无拣货行')
    pending = [i for i in items if i.status == 'pending']
    if pending:
        return error_response(f'还有 {len(pending)} 个拣货行未处理')
    wave.status = 'completed'
    wave.completed_at = current_time()
    for order in wave.orders:
        order.status = 'completed'
    db.session.commit()
    audit_log('COMPLETE', 'Wave', wave_id, {'wave_no': wave.wave_no})
    return success_response(wave.to_dict(), '波次已完成')

# ========== Audit & Inventory Logs ==========
@app.route('/api/log/audit', methods=['GET'])
def list_audit_logs():
    entity = request.args.get('entity')
    action = request.args.get('action')
    wave_id = request.args.get('wave_id')
    query = AuditLog.query
    if entity:
        query = query.filter_by(entity=entity)
    if action:
        query = query.filter_by(action=action)
    logs = query.order_by(AuditLog.id.desc()).limit(500).all()
    return success_response([l.to_dict() for l in logs])

@app.route('/api/log/inventory', methods=['GET'])
def list_inventory_logs():
    sku_id = request.args.get('sku_id')
    location_id = request.args.get('location_id')
    log_type = request.args.get('log_type')
    query = InventoryLog.query
    if sku_id:
        query = query.filter_by(sku_id=int(sku_id))
    if location_id:
        query = query.filter_by(location_id=int(location_id))
    if log_type:
        query = query.filter_by(log_type=log_type)
    logs = query.order_by(InventoryLog.id.desc()).limit(500).all()
    return success_response([l.to_dict() for l in logs])

@app.route('/api/wave/<int:wave_id>/export', methods=['GET'])
def export_wave(wave_id):
    wave = Wave.query.get(wave_id)
    if not wave:
        return error_response('波次不存在', 404)
    items = WaveItem.query.filter_by(wave_id=wave_id).all()
    filename = f'wave_{wave.wave_no}_{datetime.now().strftime("%Y%m%d%H%M%S")}.csv'
    filepath = os.path.join(app.config['EXPORT_FOLDER'], filename)
    with open(filepath, 'w', encoding='utf-8-sig', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['波次号', '状态', '创建时间', '完成时间',
                         '拣货行ID', 'SKU编码', '库位编码',
                         '需求数量', '已拣数量', '短拣数量',
                         '短拣原因', '行状态'])
        for wi in items:
            sku = SKU.query.get(wi.sku_id)
            loc = Location.query.get(wi.location_id)
            writer.writerow([
                wave.wave_no, wave.status, wave.created_at, wave.completed_at,
                wi.id, sku.sku_code if sku else '', loc.location_code if loc else '',
                wi.qty, wi.picked_qty, wi.shorted_qty,
                wi.shorted_reason or '', wi.status
            ])
    audit_log('EXPORT', 'Wave', wave_id, {'filename': filename})
    return send_from_directory(app.config['EXPORT_FOLDER'], filename, as_attachment=True, download_name=filename)

@app.route('/api/log/export', methods=['GET'])
def export_logs():
    wave_id = request.args.get('wave_id')
    if wave_id:
        return export_wave(int(wave_id))
    filename = f'audit_log_{datetime.now().strftime("%Y%m%d%H%M%S")}.csv'
    filepath = os.path.join(app.config['EXPORT_FOLDER'], filename)
    logs = AuditLog.query.order_by(AuditLog.id.desc()).all()
    with open(filepath, 'w', encoding='utf-8-sig', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['ID', '动作', '实体', '实体ID', '详情', '操作人', '时间'])
        for l in logs:
            writer.writerow([l.id, l.action, l.entity, l.entity_id, l.detail, l.user, l.created_at])
    return send_from_directory(app.config['EXPORT_FOLDER'], filename, as_attachment=True, download_name=filename)

# ========== Dashboard Stats ==========
@app.route('/api/stats', methods=['GET'])
def get_stats():
    stats = {
        'sku_count': SKU.query.count(),
        'location_count': Location.query.count(),
        'order_pending': Order.query.filter_by(status='pending').count(),
        'order_completed': Order.query.filter_by(status='completed').count(),
        'wave_pending': Wave.query.filter(Wave.status.in_(['pending', 'in_progress'])).count(),
        'wave_completed': Wave.query.filter_by(status='completed').count(),
        'total_inventory': db.session.query(db.func.sum(Location.available_qty)).scalar() or 0
    }
    return success_response(stats)

# ========== Management UI ==========
ADMIN_HTML = '''
<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<title>仓库拣货波次管理</title>
<style>
* { box-sizing: border-box; margin: 0; padding: 0; }
body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; background: #f0f2f5; color: #333; }
.header { background: #1890ff; color: #fff; padding: 16px 24px; font-size: 20px; font-weight: 600; }
.container { padding: 24px; max-width: 1400px; margin: 0 auto; }
.tabs { display: flex; gap: 4px; margin-bottom: 16px; border-bottom: 2px solid #e8e8e8; }
.tab { padding: 12px 24px; cursor: pointer; border-bottom: 3px solid transparent; font-weight: 500; }
.tab.active { border-bottom-color: #1890ff; color: #1890ff; }
.panel { background: #fff; padding: 24px; border-radius: 8px; box-shadow: 0 1px 3px rgba(0,0,0,0.08); }
.panel.hidden { display: none; }
.stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 16px; margin-bottom: 24px; }
.stat-card { background: #fff; padding: 20px; border-radius: 8px; box-shadow: 0 1px 3px rgba(0,0,0,0.08); }
.stat-card .label { color: #888; font-size: 14px; }
.stat-card .value { font-size: 28px; font-weight: 600; margin-top: 8px; color: #1890ff; }
table { width: 100%; border-collapse: collapse; margin-top: 16px; }
th, td { padding: 12px; text-align: left; border-bottom: 1px solid #eee; font-size: 14px; }
th { background: #fafafa; font-weight: 600; color: #555; }
tr:hover { background: #f5faff; }
.btn { padding: 6px 16px; border: none; border-radius: 4px; cursor: pointer; font-size: 14px; font-weight: 500; }
.btn-primary { background: #1890ff; color: #fff; }
.btn-success { background: #52c41a; color: #fff; }
.btn-danger { background: #ff4d4f; color: #fff; }
.btn-warning { background: #faad14; color: #fff; }
.btn-default { background: #fff; border: 1px solid #d9d9d9; color: #333; }
.btn:hover { opacity: 0.85; }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.form-row { display: flex; gap: 12px; margin-bottom: 16px; flex-wrap: wrap; align-items: center; }
.form-row label { font-size: 14px; min-width: 80px; color: #555; }
input, select, textarea { padding: 8px 12px; border: 1px solid #d9d9d9; border-radius: 4px; font-size: 14px; min-width: 160px; }
input:focus, select:focus, textarea:focus { outline: none; border-color: #1890ff; }
.tag { padding: 2px 8px; border-radius: 4px; font-size: 12px; display: inline-block; }
.tag-pending { background: #fff7e6; color: #fa8c16; }
.tag-confirmed { background: #f6ffed; color: #52c41a; }
.tag-completed { background: #e6f7ff; color: #1890ff; }
.tag-frozen { background: #fff1f0; color: #ff4d4f; }
.tag-cancelled { background: #f5f5f5; color: #888; }
.tag-partial { background: #fff0f6; color: #eb2f96; }
.section-title { font-size: 16px; font-weight: 600; margin-bottom: 16px; color: #333; }
.divider { height: 1px; background: #eee; margin: 20px 0; }
.file-upload { display: inline-block; padding: 8px 16px; background: #1890ff; color: #fff; border-radius: 4px; cursor: pointer; }
.file-upload input { display: none; }
.toast { position: fixed; top: 80px; right: 24px; padding: 12px 20px; border-radius: 4px; color: #fff; font-size: 14px; z-index: 9999; opacity: 0; transition: opacity 0.3s; }
.toast.success { background: #52c41a; }
.toast.error { background: #ff4d4f; }
.toast.show { opacity: 1; }
.badge { background: #ff4d4f; color: #fff; border-radius: 10px; padding: 2px 8px; font-size: 12px; }
</style>
</head>
<body>
<div class="header">🏭 仓库拣货波次管理系统</div>
<div class="container">
  <div class="stats" id="stats"></div>
  <div class="tabs">
    <div class="tab active" data-tab="sku">SKU管理</div>
    <div class="tab" data-tab="location">库位管理</div>
    <div class="tab" data-tab="order">订单管理</div>
    <div class="tab" data-tab="wave">波次管理</div>
    <div class="tab" data-tab="log">日志审计</div>
  </div>
  <div id="panel-sku" class="panel"></div>
  <div id="panel-location" class="panel hidden"></div>
  <div id="panel-order" class="panel hidden"></div>
  <div id="panel-wave" class="panel hidden"></div>
  <div id="panel-log" class="panel hidden"></div>
</div>
<div id="toast" class="toast"></div>
<script>
const API = '';
function toast(msg, type='success') {
  const t = document.getElementById('toast');
  t.className = 'toast ' + type + ' show';
  t.textContent = msg;
  setTimeout(() => t.className = 'toast', 2500);
}
async function api(url, method='GET', body=null) {
  const opts = { method, headers: {} };
  if (body) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
  const r = await fetch(API + url, opts);
  return await r.json();
}
function statusTag(status) {
  const map = {
    pending: '<span class="tag tag-pending">待处理</span>',
    in_wave: '<span class="tag tag-partial">波次中</span>',
    in_progress: '<span class="tag tag-partial">进行中</span>',
    confirmed: '<span class="tag tag-confirmed">已确认</span>',
    completed: '<span class="tag tag-completed">已完成</span>',
    partially_picked: '<span class="tag tag-partial">部分拣货</span>',
    partially_completed: '<span class="tag tag-partial">部分完成</span>',
    cancelled: '<span class="tag tag-cancelled">已取消</span>',
    frozen: '<span class="tag tag-frozen">冻结</span>',
    active: '<span class="tag tag-completed">正常</span>'
  };
  return map[status] || status;
}
async function loadStats() {
  const r = await api('/api/stats');
  if (r.success) {
    const s = r.data;
    document.getElementById('stats').innerHTML = `
      <div class="stat-card"><div class="label">SKU数量</div><div class="value">${s.sku_count}</div></div>
      <div class="stat-card"><div class="label">库位数量</div><div class="value">${s.location_count}</div></div>
      <div class="stat-card"><div class="label">总库存</div><div class="value">${s.total_inventory}</div></div>
      <div class="stat-card"><div class="label">待处理订单</div><div class="value">${s.order_pending}</div></div>
      <div class="stat-card"><div class="label">已完成订单</div><div class="value">${s.order_completed}</div></div>
      <div class="stat-card"><div class="label">进行中波次</div><div class="value">${s.wave_pending}</div></div>
    `;
  }
}
async function loadSKU() {
  const r = await api('/api/sku');
  const items = r.data || [];
  document.getElementById('panel-sku').innerHTML = `
    <div class="section-title">SKU列表</div>
    <div class="form-row">
      <label>SKU编码:</label><input id="sku_code" placeholder="例: SKU001">
      <label>名称:</label><input id="sku_name" placeholder="商品名称">
      <label>描述:</label><input id="sku_desc" placeholder="描述(可选)">
      <button class="btn btn-primary" onclick="addSKU()">+ 新增SKU</button>
    </div>
    <table><thead><tr><th>ID</th><th>SKU编码</th><th>名称</th><th>描述</th><th>创建时间</th><th>操作</th></tr></thead>
    <tbody>${items.map(s => `<tr><td>${s.id}</td><td>${s.sku_code}</td><td>${s.name}</td><td>${s.description || '-'}</td><td>${s.created_at}</td>
    <td><button class="btn btn-danger btn-sm" onclick="delSKU(${s.id}, '${s.sku_code}')">删除</button></td></tr>`).join('')}</tbody></table>
  `;
}
async function addSKU() {
  const data = { sku_code: document.getElementById('sku_code').value, name: document.getElementById('sku_name').value, description: document.getElementById('sku_desc').value };
  const r = await api('/api/sku', 'POST', data);
  r.success ? (toast(r.message), loadSKU(), loadStats()) : toast(Array.isArray(r.error)?r.error.join('; '):r.error, 'error');
}
async function delSKU(id, code) {
  if (!confirm('确认删除SKU ' + code + '?')) return;
  const r = await api('/api/sku/' + id, 'DELETE');
  r.success ? (toast(r.message), loadSKU(), loadStats()) : toast(r.error, 'error');
}
async function loadLocation() {
  const [rSku, rLoc] = await Promise.all([api('/api/sku'), api('/api/location')]);
  const skus = rSku.data || [];
  const locs = rLoc.data || [];
  const skuOpts = '<option value="">-- 未分配 --</option>' + skus.map(s => `<option value="${s.id}">${s.sku_code} ${s.name}</option>`).join('');
  document.getElementById('panel-location').innerHTML = `
    <div class="section-title">库位列表</div>
    <div class="form-row">
      <label>库位编码:</label><input id="loc_code" placeholder="例: A-01-01">
      <label>绑定SKU:</label><select id="loc_sku">${skuOpts}</select>
      <label>可用量:</label><input id="loc_qty" type="number" value="0" min="0">
      <label>优先级:</label><input id="loc_pri" type="number" value="100">
      <label><input type="checkbox" id="loc_frozen"> 冻结</label>
      <button class="btn btn-primary" onclick="addLocation()">+ 新增库位</button>
    </div>
    <table><thead><tr><th>ID</th><th>库位</th><th>SKU</th><th>可用量</th><th>优先级</th><th>状态</th><th>操作</th></tr></thead>
    <tbody>${locs.map(l => `<tr><td>${l.id}</td><td>${l.location_code}</td><td>${l.sku_code || '-'}</td><td>${l.available_qty}</td><td>${l.priority}</td>
    <td>${l.frozen ? '<span class="tag tag-frozen">冻结</span>' : '<span class="tag tag-completed">正常</span>'}</td>
    <td>
      <button class="btn btn-default btn-sm" onclick="editLocQty(${l.id}, ${l.available_qty})">改库存</button>
      <button class="btn btn-warning btn-sm" onclick="toggleLocFrozen(${l.id}, ${l.frozen})">${l.frozen?'解冻':'冻结'}</button>
      <button class="btn btn-danger btn-sm" onclick="delLoc(${l.id})">删除</button>
    </td></tr>`).join('')}</tbody></table>
  `;
}
async function addLocation() {
  const data = {
    location_code: document.getElementById('loc_code').value,
    sku_id: parseInt(document.getElementById('loc_sku').value) || null,
    available_qty: parseInt(document.getElementById('loc_qty').value) || 0,
    priority: parseInt(document.getElementById('loc_pri').value) || 100,
    frozen: document.getElementById('loc_frozen').checked
  };
  const r = await api('/api/location', 'POST', data);
  r.success ? (toast(r.message), loadLocation(), loadStats()) : toast(Array.isArray(r.error)?r.error.join('; '):r.error, 'error');
}
async function editLocQty(id, cur) {
  const v = prompt('输入新的可用量:', cur);
  if (v === null) return;
  const r = await api('/api/location/' + id, 'PUT', { available_qty: parseInt(v) });
  r.success ? (toast(r.message), loadLocation(), loadStats()) : toast(r.error, 'error');
}
async function toggleLocFrozen(id, cur) {
  const r = await api('/api/location/' + id, 'PUT', { frozen: !cur });
  r.success ? (toast(r.message), loadLocation()) : toast(r.error, 'error');
}
async function delLoc(id) {
  if (!confirm('确认删除该库位?')) return;
  const r = await api('/api/location/' + id, 'DELETE');
  r.success ? (toast(r.message), loadLocation(), loadStats()) : toast(r.error, 'error');
}
async function loadOrder() {
  const r = await api('/api/order');
  const orders = r.data || [];
  document.getElementById('panel-order').innerHTML = `
    <div class="section-title">订单管理</div>
    <div class="form-row">
      <label class="file-upload">📤 导入订单CSV<input type="file" accept=".csv" onchange="importOrder(event)"></label>
      <span style="color:#888;font-size:13px;">CSV格式: order_no, sku_code, qty</span>
      <button class="btn btn-warning" onclick="loadOrder()">🔄 刷新</button>
    </div>
    <table><thead><tr><th>ID</th><th>订单号</th><th>状态</th><th>明细数</th><th>所属波次</th><th>创建时间</th></tr></thead>
    <tbody>${orders.map(o => `<tr><td>${o.id}</td><td>${o.order_no}</td><td>${statusTag(o.status)}</td>
    <td>${o.item_count}</td><td>${o.wave_no || '-'}</td><td>${o.created_at}</td></tr>`).join('')}</tbody></table>
  `;
}
async function importOrder(e) {
  const f = e.target.files[0];
  if (!f) return;
  const fd = new FormData();
  fd.append('file', f);
  const r = await fetch(API + '/api/order/import', { method: 'POST', body: fd }).then(r => r.json());
  r.success ? (toast(r.message), loadOrder(), loadStats()) : toast(Array.isArray(r.error)?r.error.join('; '):r.error, 'error');
}
async function loadWave() {
  const r = await api('/api/wave');
  const waves = r.data || [];
  const pendingOrders = (await api('/api/order?status=pending')).data || [];
  document.getElementById('panel-wave').innerHTML = `
    <div class="section-title">波次管理</div>
    <div class="form-row">
      <button class="btn btn-success" onclick="generateWave()">⚡ 生成波次 (待处理订单: ${pendingOrders.length})</button>
      <button class="btn btn-default" onclick="loadWave()">🔄 刷新</button>
    </div>
    <table><thead><tr><th>ID</th><th>波次号</th><th>状态</th><th>订单数</th><th>拣货行数</th><th>已拣数/需求数</th><th>创建时间</th><th>操作</th></tr></thead>
    <tbody>${waves.map(w => `<tr><td>${w.id}</td><td><a href="#" onclick="viewWave(${w.id});return false;">${w.wave_no}</a></td><td>${statusTag(w.status)}</td>
    <td>${w.order_count}</td><td>${w.item_count}</td><td>${w.total_picked}/${w.total_qty}</td><td>${w.created_at}</td>
    <td>
      <button class="btn btn-default btn-sm" onclick="viewWave(${w.id})">详情</button>
      <button class="btn btn-warning btn-sm" onclick="exportWave(${w.id})">导出</button>
      ${w.status !== 'completed' ? `<button class="btn btn-success btn-sm" onclick="completeWave(${w.id})">标记完成</button>` : ''}
    </td></tr>`).join('')}</tbody></table>
    <div id="wave-detail" style="margin-top:24px;"></div>
  `;
}
async function generateWave() {
  const r = await api('/api/wave/generate', 'POST', {});
  r.success ? (toast(r.message), loadWave(), loadOrder(), loadStats()) : toast(Array.isArray(r.error)?r.error.join('; '):r.error, 'error');
}
async function viewWave(id) {
  const r = await api('/api/wave/' + id);
  if (!r.success) { toast(r.error, 'error'); return; }
  const w = r.data;
  const html = `
    <div class="divider"></div>
    <div class="section-title">波次详情 - ${w.wave_no} ${statusTag(w.status)}</div>
    <table><thead><tr><th>行ID</th><th>SKU</th><th>库位</th><th>需求</th><th>已拣</th><th>短拣</th><th>短拣原因</th><th>状态</th><th>操作</th></tr></thead>
    <tbody>${w.items.map(i => `<tr><td>${i.id}</td><td>${i.sku_code}</td><td>${i.location_code}</td>
    <td>${i.qty}</td><td>${i.picked_qty}</td><td>${i.shorted_qty}</td><td>${i.shorted_reason || '-'}</td>
    <td>${statusTag(i.status)}</td>
    <td>
      ${i.status !== 'confirmed' && i.status !== 'cancelled' ? `<button class="btn btn-success btn-sm" onclick="pickItem(${i.id}, ${i.qty - i.picked_qty})">确认拣货</button>` : ''}
      ${i.picked_qty > 0 && i.status !== 'cancelled' ? `<button class="btn btn-danger btn-sm" onclick="rollbackItem(${i.id})">回滚释放</button>` : ''}
    </td></tr>`).join('')}</tbody></table>
  `;
  document.getElementById('wave-detail').innerHTML = html;
}
async function pickItem(id, need) {
  const qtyStr = prompt('输入拣货数量 (短拣请小于需求数):', need);
  if (qtyStr === null) return;
  const qty = parseInt(qtyStr);
  let reason = '';
  if (qty < need) {
    reason = prompt('请输入短拣原因:', '库存不足');
    if (!reason) { toast('短拣必须填写原因', 'error'); return; }
  }
  const r = await api('/api/wave/item/' + id + '/pick', 'POST', { picked_qty: qty, shorted_reason: reason });
  r.success ? (toast(r.message), loadWave()) : toast(Array.isArray(r.error)?r.error.join('; '):r.error, 'error');
}
async function rollbackItem(id) {
  if (!confirm('确认回滚该拣货行? 已拣库存将被释放。')) return;
  const reason = prompt('回滚原因:', '操作错误');
  const r = await api('/api/wave/item/' + id + '/rollback', 'POST', { reason: reason || '' });
  r.success ? (toast(r.message), loadWave(), loadStats()) : toast(Array.isArray(r.error)?r.error.join('; '):r.error, 'error');
}
async function completeWave(id) {
  if (!confirm('确认标记该波次完成?')) return;
  const r = await api('/api/wave/' + id + '/complete', 'POST');
  r.success ? (toast(r.message), loadWave(), loadOrder(), loadStats()) : toast(Array.isArray(r.error)?r.error.join('; '):r.error, 'error');
}
async function exportWave(id) {
  window.open(API + '/api/wave/' + id + '/export');
}
async function loadLog() {
  const [rAudit, rInv] = await Promise.all([api('/api/log/audit'), api('/api/log/inventory')]);
  const audits = rAudit.data || [];
  const invs = rInv.data || [];
  document.getElementById('panel-log').innerHTML = `
    <div class="section-title">审计日志 <button class="btn btn-default" onclick="location.href='${API}/api/log/export'">📥 导出全部</button></div>
    <table><thead><tr><th>ID</th><th>时间</th><th>动作</th><th>实体</th><th>实体ID</th><th>详情</th><th>操作人</th></tr></thead>
    <tbody>${audits.map(a => `<tr><td>${a.id}</td><td>${a.created_at}</td><td>${a.action}</td><td>${a.entity}</td><td>${a.entity_id}</td><td style="max-width:400px;overflow:hidden;text-overflow:ellipsis;">${a.detail}</td><td>${a.user}</td></tr>`).join('')}</tbody></table>
    <div class="divider"></div>
    <div class="section-title">库存变动日志</div>
    <table><thead><tr><th>ID</th><th>时间</th><th>SKU</th><th>库位</th><th>变动数量</th><th>类型</th><th>关联ID</th><th>原因</th></tr></thead>
    <tbody>${invs.map(i => `<tr><td>${i.id}</td><td>${i.created_at}</td><td>${i.sku_code}</td><td>${i.location_code}</td>
    <td style="color:${i.change_qty<0?'#ff4d4f':'#52c41a'};font-weight:600;">${i.change_qty>0?'+':''}${i.change_qty}</td>
    <td>${i.log_type}</td><td>${i.ref_id}</td><td>${i.reason || '-'}</td></tr>`).join('')}</tbody></table>
  `;
}
document.querySelectorAll('.tab').forEach(t => {
  t.onclick = () => {
    document.querySelectorAll('.tab').forEach(x => x.classList.remove('active'));
    t.classList.add('active');
    document.querySelectorAll('.panel').forEach(p => p.classList.add('hidden'));
    document.getElementById('panel-' + t.dataset.tab).classList.remove('hidden');
  };
});
document.querySelector('.tab[data-tab="sku"]').onclick = () => {
  document.querySelectorAll('.tab').forEach(x => x.classList.remove('active'));
  document.querySelector('.tab[data-tab="sku"]').classList.add('active');
  document.querySelectorAll('.panel').forEach(p => p.classList.add('hidden'));
  document.getElementById('panel-sku').classList.remove('hidden');
  loadSKU();
};
document.querySelector('.tab[data-tab="location"]').onclick = () => {
  document.querySelectorAll('.tab').forEach(x => x.classList.remove('active'));
  document.querySelector('.tab[data-tab="location"]').classList.add('active');
  document.querySelectorAll('.panel').forEach(p => p.classList.add('hidden'));
  document.getElementById('panel-location').classList.remove('hidden');
  loadLocation();
};
document.querySelector('.tab[data-tab="order"]').onclick = () => {
  document.querySelectorAll('.tab').forEach(x => x.classList.remove('active'));
  document.querySelector('.tab[data-tab="order"]').classList.add('active');
  document.querySelectorAll('.panel').forEach(p => p.classList.add('hidden'));
  document.getElementById('panel-order').classList.remove('hidden');
  loadOrder();
};
document.querySelector('.tab[data-tab="wave"]').onclick = () => {
  document.querySelectorAll('.tab').forEach(x => x.classList.remove('active'));
  document.querySelector('.tab[data-tab="wave"]').classList.add('active');
  document.querySelectorAll('.panel').forEach(p => p.classList.add('hidden'));
  document.getElementById('panel-wave').classList.remove('hidden');
  loadWave();
};
document.querySelector('.tab[data-tab="log"]').onclick = () => {
  document.querySelectorAll('.tab').forEach(x => x.classList.remove('active'));
  document.querySelector('.tab[data-tab="log"]').classList.add('active');
  document.querySelectorAll('.panel').forEach(p => p.classList.add('hidden'));
  document.getElementById('panel-log').classList.remove('hidden');
  loadLog();
};
loadStats();
loadSKU();
</script>
</body>
</html>
'''

@app.route('/')
def admin_page():
    return render_template_string(ADMIN_HTML)

def init_db():
    with app.app_context():
        db.create_all()

if __name__ == '__main__':
    init_db()
    app.run(host='0.0.0.0', port=5000, debug=False)
