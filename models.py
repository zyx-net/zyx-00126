from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

class SKU(db.Model):
    __tablename__ = 'sku'
    id = db.Column(db.Integer, primary_key=True)
    sku_code = db.Column(db.String(64), unique=True, nullable=False, index=True)
    name = db.Column(db.String(255), nullable=False)
    description = db.Column(db.String(500), default='')
    created_at = db.Column(db.DateTime, nullable=False)
    locations = db.relationship('Location', backref='sku', lazy='dynamic')

    def to_dict(self):
        return {
            'id': self.id,
            'sku_code': self.sku_code,
            'name': self.name,
            'description': self.description,
            'created_at': self.created_at.strftime('%Y-%m-%d %H:%M:%S') if self.created_at else ''
        }


class Location(db.Model):
    __tablename__ = 'location'
    id = db.Column(db.Integer, primary_key=True)
    location_code = db.Column(db.String(64), unique=True, nullable=False, index=True)
    sku_id = db.Column(db.Integer, db.ForeignKey('sku.id'), nullable=True)
    available_qty = db.Column(db.Integer, default=0, nullable=False)
    reserved_qty = db.Column(db.Integer, default=0, nullable=False)
    frozen = db.Column(db.Boolean, default=False, nullable=False)
    priority = db.Column(db.Integer, default=100, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False)

    def to_dict(self):
        return {
            'id': self.id,
            'location_code': self.location_code,
            'sku_id': self.sku_id,
            'sku_code': self.sku.sku_code if self.sku else '',
            'sku_name': self.sku.name if self.sku else '',
            'available_qty': self.available_qty,
            'reserved_qty': self.reserved_qty,
            'free_qty': self.available_qty - self.reserved_qty,
            'frozen': self.frozen,
            'priority': self.priority,
            'created_at': self.created_at.strftime('%Y-%m-%d %H:%M:%S') if self.created_at else ''
        }


class Order(db.Model):
    __tablename__ = 'order_info'
    id = db.Column(db.Integer, primary_key=True)
    order_no = db.Column(db.String(64), unique=True, nullable=False, index=True)
    status = db.Column(db.String(32), default='pending', nullable=False)
    wave_id = db.Column(db.Integer, db.ForeignKey('wave.id'), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False)
    items = db.relationship('OrderItem', backref='order', lazy='dynamic', cascade='all, delete-orphan')
    wave = db.relationship('Wave', backref='orders', foreign_keys=[wave_id])

    def to_dict(self):
        return {
            'id': self.id,
            'order_no': self.order_no,
            'status': self.status,
            'wave_id': self.wave_id,
            'wave_no': self.wave.wave_no if self.wave else '',
            'item_count': self.items.count(),
            'created_at': self.created_at.strftime('%Y-%m-%d %H:%M:%S') if self.created_at else ''
        }


class OrderItem(db.Model):
    __tablename__ = 'order_item'
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey('order_info.id'), nullable=False)
    sku_id = db.Column(db.Integer, db.ForeignKey('sku.id'), nullable=False)
    qty = db.Column(db.Integer, nullable=False)
    sku = db.relationship('SKU')

    def to_dict(self):
        return {
            'id': self.id,
            'order_id': self.order_id,
            'sku_id': self.sku_id,
            'sku_code': self.sku.sku_code if self.sku else '',
            'sku_name': self.sku.name if self.sku else '',
            'qty': self.qty
        }


class Wave(db.Model):
    __tablename__ = 'wave'
    id = db.Column(db.Integer, primary_key=True)
    wave_no = db.Column(db.String(64), unique=True, nullable=False, index=True)
    status = db.Column(db.String(32), default='pending', nullable=False)
    created_at = db.Column(db.DateTime, nullable=False)
    completed_at = db.Column(db.DateTime, nullable=True)
    items = db.relationship('WaveItem', backref='wave', lazy='dynamic', cascade='all, delete-orphan')

    def to_dict(self, include_items=False):
        total_qty = 0
        total_picked = 0
        total_shorted = 0
        for wi in self.items:
            total_qty += wi.qty
            total_picked += wi.picked_qty
            total_shorted += wi.shorted_qty
        result = {
            'id': self.id,
            'wave_no': self.wave_no,
            'status': self.status,
            'order_count': len(self.orders),
            'item_count': self.items.count(),
            'total_qty': total_qty,
            'total_picked': total_picked,
            'total_shorted': total_shorted,
            'created_at': self.created_at.strftime('%Y-%m-%d %H:%M:%S') if self.created_at else '',
            'completed_at': self.completed_at.strftime('%Y-%m-%d %H:%M:%S') if self.completed_at else ''
        }
        if include_items:
            result['items'] = [wi.to_dict() for wi in self.items]
        return result


class WaveItem(db.Model):
    __tablename__ = 'wave_item'
    id = db.Column(db.Integer, primary_key=True)
    wave_id = db.Column(db.Integer, db.ForeignKey('wave.id'), nullable=False)
    sku_id = db.Column(db.Integer, db.ForeignKey('sku.id'), nullable=False)
    location_id = db.Column(db.Integer, db.ForeignKey('location.id'), nullable=False)
    qty = db.Column(db.Integer, nullable=False)
    picked_qty = db.Column(db.Integer, default=0, nullable=False)
    shorted_qty = db.Column(db.Integer, default=0, nullable=False)
    shorted_reason = db.Column(db.String(500), nullable=True)
    status = db.Column(db.String(32), default='pending', nullable=False)
    sku = db.relationship('SKU')
    location = db.relationship('Location')

    def to_dict(self):
        return {
            'id': self.id,
            'wave_id': self.wave_id,
            'sku_id': self.sku_id,
            'sku_code': self.sku.sku_code if self.sku else '',
            'sku_name': self.sku.name if self.sku else '',
            'location_id': self.location_id,
            'location_code': self.location.location_code if self.location else '',
            'qty': self.qty,
            'picked_qty': self.picked_qty,
            'shorted_qty': self.shorted_qty,
            'shorted_reason': self.shorted_reason,
            'status': self.status
        }


class InventoryLog(db.Model):
    __tablename__ = 'inventory_log'
    id = db.Column(db.Integer, primary_key=True)
    sku_id = db.Column(db.Integer, db.ForeignKey('sku.id'), nullable=False, index=True)
    location_id = db.Column(db.Integer, db.ForeignKey('location.id'), nullable=False, index=True)
    change_qty = db.Column(db.Integer, nullable=False)
    log_type = db.Column(db.String(32), nullable=False)
    ref_id = db.Column(db.Integer, nullable=True)
    reason = db.Column(db.String(500), default='')
    created_at = db.Column(db.DateTime, nullable=False)
    sku = db.relationship('SKU')
    location = db.relationship('Location')

    def to_dict(self):
        return {
            'id': self.id,
            'sku_id': self.sku_id,
            'sku_code': self.sku.sku_code if self.sku else '',
            'location_id': self.location_id,
            'location_code': self.location.location_code if self.location else '',
            'change_qty': self.change_qty,
            'log_type': self.log_type,
            'ref_id': self.ref_id,
            'reason': self.reason,
            'created_at': self.created_at.strftime('%Y-%m-%d %H:%M:%S') if self.created_at else ''
        }


class AuditLog(db.Model):
    __tablename__ = 'audit_log'
    id = db.Column(db.Integer, primary_key=True)
    action = db.Column(db.String(32), nullable=False, index=True)
    entity = db.Column(db.String(64), nullable=False, index=True)
    entity_id = db.Column(db.Integer, nullable=False)
    detail = db.Column(db.Text, default='')
    user = db.Column(db.String(64), default='system')
    created_at = db.Column(db.DateTime, nullable=False)

    def to_dict(self):
        return {
            'id': self.id,
            'action': self.action,
            'entity': self.entity,
            'entity_id': self.entity_id,
            'detail': self.detail,
            'user': self.user,
            'created_at': self.created_at.strftime('%Y-%m-%d %H:%M:%S') if self.created_at else ''
        }
