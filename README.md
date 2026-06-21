# 仓库拣货波次后端服务

一个基于 Flask + SQLite 的仓库拣货波次管理系统，提供 REST API 和简易管理页面。

## 功能特性

- ✅ **库存配置**：SKU 管理、库位管理、可用量维护、冻结状态、拣货优先级
- ✅ **订单导入**：CSV 格式批量导入订单，支持校验错误行
- ✅ **波次生成**：按优先级分配库存，自动生成拣货波次
- ✅ **拣货确认**：逐行确认拣货数量，扣减库存并记录变动日志
- ✅ **短拣处理**：记录短拣数量和原因，异常状态自动标记
- ✅ **回滚释放**：拣货错误可回滚，自动释放库存
- ✅ **审计日志**：所有操作留痕，支持按波次导出
- ✅ **数据一致性**：重启后库存、波次状态、短拣记录全部一致

## 错误校验

| 场景 | 错误信息 |
|------|---------|
| 未知 SKU | 第N行: 未知SKU "XXX" |
| 数量非法 | 第N行: 数量非法 "XXX" / 拣货数量非法 |
| 冻结库位 | 库位已冻结，不可拣货 |
| 库存不足 | SKU XXX 库存不足，缺 N 件 / 库位可用量 N 不足 |
| 重复确认 | 该拣货行已确认，不可重复操作 |
| 非法回滚 | 该拣货行尚未拣货，无需回滚 |
| 双扣库存 | 基于行级已拣数量校验 + 数据库行级锁 + 事务，防止双扣 |
| 库存超卖 | 波次生成时预占库存，可用库存 = 实际库存 - 预占库存 |

## 快速开始

### 1. 安装依赖

```bash
pip install -r requirements.txt
```

### 2. 启动服务

```bash
python app.py
```

服务将运行在 `http://localhost:5000`

### 3. 访问管理页面

浏览器打开：`http://localhost:5000/`

## 数据存储位置

所有数据存储在项目根目录的 `data/` 文件夹下：

```
data/
├── db/
│   └── warehouse.db      # SQLite 数据库文件（库存、订单、波次、日志）
├── uploads/              # 上传的订单 CSV 文件
└── exports/              # 导出的波次和日志 CSV
```

## 技术实现细节

### 核心机制

1. **库存预占机制**
   - 波次生成时立即预占库存（`reserved_qty`）
   - 可用库存 = 实际库存 (`available_qty`) - 预占库存 (`reserved_qty`)
   - 拣货确认时扣减实际库存和预占库存
   - 短拣部分自动释放预占
   - 回滚时恢复实际库存和预占库存

2. **双扣库存防护**
   - 数据库行级锁 (`with_for_update()`) 防止并发扣减
   - 嵌套事务 (`begin_nested()`) 确保原子性
   - 已拣数量校验，防止重复确认

3. **数据一致性保障**
   - 所有写操作使用数据库事务
   - 异常自动回滚
   - SQLite 持久化存储，重启后数据完整
   - 库存变动日志完整记录每一次变更

4. **波次分配规则**
   - 跳过冻结库位 (`frozen=true`)
   - 按 `priority` 升序分配（数字越小优先级越高）
   - 同一库位同一波次只分配一次
   - 库存不足则整波次失败，不部分分配

### 数据模型

| 表名 | 说明 |
|------|------|
| `sku` | 商品SKU信息 |
| `location` | 库位信息（含库存、预占、冻结、优先级） |
| `order_info` | 订单主表 |
| `order_item` | 订单明细表 |
| `wave` | 波次主表 |
| `wave_item` | 波次拣货行 |
| `inventory_log` | 库存变动日志（PICK/ROLLBACK） |
| `audit_log` | 操作审计日志 |

### 运行测试

```bash
# 运行完整端到端测试
python test_e2e.py
```

测试覆盖：
- 完整业务流程（创建→导入→生成→拣货→短拣→回滚→导出）
- 所有错误场景（未知SKU、非法数量、冻结库位、库存不足等）
- 数据一致性验证

## API 文档

所有接口基础 URL: `http://localhost:5000/api`

统一返回格式：
```json
{
  "success": true,
  "data": {},
  "message": "操作成功"
}
```

错误返回：
```json
{
  "success": false,
  "error": "错误信息或错误数组"
}
```

---

### 1. SKU 管理

#### 创建 SKU
```bash
POST /api/sku
Content-Type: application/json

{
  "sku_code": "SKU001",
  "name": "商品A",
  "description": "这是商品A的描述"
}
```

#### 查询 SKU 列表
```bash
GET /api/sku
```

#### 更新 SKU
```bash
PUT /api/sku/1
Content-Type: application/json

{
  "name": "商品A-新名称",
  "description": "新描述"
}
```

#### 删除 SKU
```bash
DELETE /api/sku/1
```

---

### 2. 库位管理

#### 创建库位
```bash
POST /api/location
Content-Type: application/json

{
  "location_code": "A-01-01",
  "sku_id": 1,
  "available_qty": 100,
  "frozen": false,
  "priority": 10
}
```

- `priority`: 数字越小优先级越高，拣货时优先分配
- `frozen`: 冻结库位不可用于波次分配和拣货

#### 查询库位列表
```bash
GET /api/location
```

#### 更新库位
```bash
PUT /api/location/1
Content-Type: application/json

{
  "available_qty": 200,
  "frozen": true,
  "priority": 20
}
```

#### 删除库位
```bash
DELETE /api/location/1
```

---

### 3. 订单导入

#### 导入订单 CSV
```bash
POST /api/order/import
Content-Type: multipart/form-data

file: sample_orders.csv
```

CSV 格式（UTF-8，首行表头）：
```csv
order_no,sku_code,qty
ORD001,SKU001,5
ORD001,SKU002,3
ORD002,SKU001,2
```

#### 查询订单列表
```bash
GET /api/order
GET /api/order?status=pending    # pending / in_wave / completed
```

---

### 4. 波次管理

#### 生成波次
```bash
POST /api/wave/generate
Content-Type: application/json

{}
```

或指定订单：
```bash
POST /api/wave/generate
Content-Type: application/json

{
  "order_ids": [1, 2, 3]
}
```

**分配规则**：
1. 跳过冻结库位（`frozen=true`）
2. 按 `priority` 升序（数字越小越优先）
3. 同一 SKU 同一库位只分配一次
4. 库存不足则整波次失败并报错

#### 查询波次列表
```bash
GET /api/wave
```

#### 查询波次详情
```bash
GET /api/wave/1
```

#### 标记波次完成
```bash
POST /api/wave/1/complete
```

#### 导出波次 CSV
```bash
GET /api/wave/1/export
```

---

### 5. 拣货操作

#### 确认拣货
```bash
POST /api/wave/item/1/pick
Content-Type: application/json

{
  "picked_qty": 5,
  "shorted_reason": ""
}
```

- `picked_qty`: 实际拣货数量，默认等于需求数量
- `shorted_reason`: 短拣时必填（picked_qty < 需求数量）

#### 回滚释放（撤销拣货）
```bash
POST /api/wave/item/1/rollback
Content-Type: application/json

{
  "reason": "拣货错误，重新操作"
}
```

回滚后库存自动加回，拣货行重置为待拣状态。

---

### 6. 日志查询与导出

#### 审计日志
```bash
GET /api/log/audit
GET /api/log/audit?entity=Wave
GET /api/log/audit?action=PICK
```

#### 库存变动日志
```bash
GET /api/log/inventory
GET /api/log/inventory?sku_id=1
GET /api/log/inventory?location_id=1
GET /api/log/inventory?log_type=PICK   # PICK / ROLLBACK
```

#### 导出审计日志
```bash
GET /api/log/export
GET /api/log/export?wave_id=1    # 等价于导出指定波次
```

---

### 7. 统计看板
```bash
GET /api/stats
```

---

## 完整端到端测试流程

```bash
# 1. 创建 SKU
curl -X POST http://localhost:5000/api/sku \
  -H "Content-Type: application/json" \
  -d '{"sku_code":"SKU001","name":"商品A"}'

curl -X POST http://localhost:5000/api/sku \
  -H "Content-Type: application/json" \
  -d '{"sku_code":"SKU002","name":"商品B"}'

# 2. 创建库位并补货
curl -X POST http://localhost:5000/api/location \
  -H "Content-Type: application/json" \
  -d '{"location_code":"A-01-01","sku_id":1,"available_qty":50,"priority":10}'

curl -X POST http://localhost:5000/api/location \
  -H "Content-Type: application/json" \
  -d '{"location_code":"A-01-02","sku_id":1,"available_qty":30,"priority":20}'

curl -X POST http://localhost:5000/api/location \
  -H "Content-Type: application/json" \
  -d '{"location_code":"B-01-01","sku_id":2,"available_qty":100,"priority":5}'

# 3. 导入订单（使用 sample_orders.csv 或通过管理页面上传）
curl -X POST http://localhost:5000/api/order/import \
  -F "file=@sample_orders.csv"

# 4. 生成波次
curl -X POST http://localhost:5000/api/wave/generate \
  -H "Content-Type: application/json" \
  -d '{}'

# 5. 查询波次获取 item_id
curl http://localhost:5000/api/wave/1

# 6. 确认拣货（正常）
curl -X POST http://localhost:5000/api/wave/item/1/pick \
  -H "Content-Type: application/json" \
  -d '{"picked_qty":5}'

# 7. 短拣（记录原因）
curl -X POST http://localhost:5000/api/wave/item/2/pick \
  -H "Content-Type: application/json" \
  -d '{"picked_qty":2,"shorted_reason":"货架上只有2件"}'

# 8. 回滚释放
curl -X POST http://localhost:5000/api/wave/item/1/rollback \
  -H "Content-Type: application/json" \
  -d '{"reason":"拣错货位了"}'

# 9. 导出波次
curl http://localhost:5000/api/wave/1/export -o wave_export.csv

# 10. 查询审计日志
curl http://localhost:5000/api/log/audit

# 11. 查询库存变动
curl http://localhost:5000/api/log/inventory
```

## 项目结构

```
.
├── app.py              # 主程序：API 路由 + 管理页面
├── models.py           # 数据模型
├── config.py           # 配置
├── requirements.txt    # 依赖
├── sample_orders.csv   # 样例订单
├── README.md           # 本文档
└── data/               # 运行时数据
    ├── db/warehouse.db
    ├── uploads/
    └── exports/
```
