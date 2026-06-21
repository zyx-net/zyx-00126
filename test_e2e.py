import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app import app, db

def log_test(name, passed, detail=''):
    status = '✅ PASS' if passed else '❌ FAIL'
    print(f'{status} - {name}')
    if detail and not passed:
        print(f'   详情: {detail}')
    return passed

def api(client, method, path, **kwargs):
    if method == 'GET':
        r = client.get(path, **kwargs)
    elif method == 'POST':
        r = client.post(path, **kwargs)
    elif method == 'PUT':
        r = client.put(path, **kwargs)
    elif method == 'DELETE':
        r = client.delete(path, **kwargs)
    else:
        raise ValueError(f'Unsupported method: {method}')
    
    try:
        return r.status_code, r.get_json()
    except:
        return r.status_code, r.get_data(as_text=True)

def init_test_db():
    with app.app_context():
        db.drop_all()
        db.create_all()

def test_full_flow():
    print('\n=== 完整业务流程测试 ===')
    results = []
    
    client = app.test_client()
    
    with app.app_context():
        # 1. 创建 SKU
        _, r = api(client, 'POST', '/api/sku', json={'sku_code': 'SKU001', 'name': '商品A'})
        results.append(log_test('创建 SKU001', r['success'], str(r)))
        
        _, r = api(client, 'POST', '/api/sku', json={'sku_code': 'SKU002', 'name': '商品B'})
        results.append(log_test('创建 SKU002', r['success'], str(r)))
        
        # 2. 创建库位
        _, r = api(client, 'POST', '/api/location', json={
            'location_code': 'A-01-01', 'sku_id': 1, 'available_qty': 50, 'priority': 10
        })
        results.append(log_test('创建库位 A-01-01 (50件)', r['success'], str(r)))
        
        _, r = api(client, 'POST', '/api/location', json={
            'location_code': 'B-01-01', 'sku_id': 2, 'available_qty': 10, 'priority': 5
        })
        results.append(log_test('创建库位 B-01-01 (10件)', r['success'], str(r)))
        
        # 3. 导入订单
        csv_content = '''order_no,sku_code,qty
ORD001,SKU001,5
ORD001,SKU002,3
ORD002,SKU001,2'''
        
        with open('_test.csv', 'w', encoding='utf-8') as f:
            f.write(csv_content)
        with open('_test.csv', 'rb') as f:
            _, r = api(client, 'POST', '/api/order/import', data={'file': (f, '_test.csv')})
        os.remove('_test.csv')
        results.append(log_test('导入订单 (2个订单, 3个明细)', r['success'], str(r)))
        
        # 4. 生成波次
        _, r = api(client, 'POST', '/api/wave/generate', json={})
        results.append(log_test('生成波次', r['success'], str(r)))
        wave_id = r['data']['id']
        
        # 验证预占
        _, r = api(client, 'GET', '/api/location')
        locs = {l['location_code']: l for l in r['data']}
        results.append(log_test('库位A-01-01预占7件', locs['A-01-01']['reserved_qty'] == 7, str(locs['A-01-01'])))
        results.append(log_test('库位B-01-01预占3件', locs['B-01-01']['reserved_qty'] == 3, str(locs['B-01-01'])))
        
        # 5. 获取波次详情
        _, r = api(client, 'GET', f'/api/wave/{wave_id}')
        items = r['data']['items']
        results.append(log_test('波次包含2个拣货行', len(items) == 2, str(items)))
        
        item_sku1 = [i for i in items if i['sku_code'] == 'SKU001'][0]
        item_sku2 = [i for i in items if i['sku_code'] == 'SKU002'][0]
        
        # 6. 正常拣货 - SKU001 需求7件，拣7件
        _, r = api(client, 'POST', f'/api/wave/item/{item_sku1["id"]}/pick', json={'picked_qty': 7})
        results.append(log_test('正常拣货 SKU001 (7件)', r['success'], str(r)))
        
        # 验证库存扣减
        _, r = api(client, 'GET', '/api/location')
        locs = {l['location_code']: l for l in r['data']}
        results.append(log_test('A-01-01可用量 50-7=43', locs['A-01-01']['available_qty'] == 43, str(locs['A-01-01'])))
        results.append(log_test('A-01-01预占量 7-7=0', locs['A-01-01']['reserved_qty'] == 0, str(locs['A-01-01'])))
        
        # 7. 重复确认应失败
        _, r = api(client, 'POST', f'/api/wave/item/{item_sku1["id"]}/pick', json={'picked_qty': 7})
        results.append(log_test('重复确认应失败', not r['success'], str(r)))
        
        # 8. 短拣 - SKU002 需求3件，只拣2件
        _, r = api(client, 'POST', f'/api/wave/item/{item_sku2["id"]}/pick', json={
            'picked_qty': 2, 'shorted_reason': '货架上只有2件'
        })
        results.append(log_test('短拣 SKU002 (需3拣2)', r['success'], str(r)))
        
        # 验证短拣后库存
        _, r = api(client, 'GET', '/api/location')
        locs = {l['location_code']: l for l in r['data']}
        results.append(log_test('B-01-01可用量 10-2=8', locs['B-01-01']['available_qty'] == 8, str(locs['B-01-01'])))
        results.append(log_test('B-01-01预占量 3-2-1=0', locs['B-01-01']['reserved_qty'] == 0, str(locs['B-01-01'])))
        
        # 9. 回滚 SKU001 的拣货
        _, r = api(client, 'POST', f'/api/wave/item/{item_sku1["id"]}/rollback', json={'reason': '拣错货位'})
        results.append(log_test('回滚 SKU001 拣货', r['success'], str(r)))
        
        # 验证回滚后库存
        _, r = api(client, 'GET', '/api/location')
        locs = {l['location_code']: l for l in r['data']}
        results.append(log_test('A-01-01可用量恢复 43+7=50', locs['A-01-01']['available_qty'] == 50, str(locs['A-01-01'])))
        results.append(log_test('A-01-01预占量恢复 0+7=7', locs['A-01-01']['reserved_qty'] == 7, str(locs['A-01-01'])))
        
        # 10. 回滚未拣货行应失败（现在状态是pending）
        _, r = api(client, 'POST', f'/api/wave/item/{item_sku1["id"]}/rollback', json={'reason': '测试'})
        results.append(log_test('回滚未拣货行应失败', not r['success'], str(r)))
        
        # 11. 导出波次
        status, r = api(client, 'GET', f'/api/wave/{wave_id}/export')
        results.append(log_test('导出波次 CSV', status == 200, str(status)))
        
        # 12. 查询审计日志
        _, r = api(client, 'GET', '/api/log/audit')
        results.append(log_test('审计日志存在', len(r['data']) >= 5, f'日志数: {len(r["data"])}'))
        
        # 13. 查询库存变动日志
        _, r = api(client, 'GET', '/api/log/inventory')
        pick_logs = [l for l in r['data'] if l['log_type'] == 'PICK']
        rollback_logs = [l for l in r['data'] if l['log_type'] == 'ROLLBACK']
        results.append(log_test('拣货日志存在', len(pick_logs) >= 2, f'拣货日志: {len(pick_logs)}'))
        results.append(log_test('回滚日志存在', len(rollback_logs) >= 1, f'回滚日志: {len(rollback_logs)}'))
        
        return all(results)

def test_error_handling():
    print('\n=== 错误处理测试 ===')
    results = []
    
    client = app.test_client()
    
    with app.app_context():
        # 1. 未知 SKU
        csv_content = '''order_no,sku_code,qty
ORD999,UNKNOWN,1'''
        with open('_test.csv', 'w', encoding='utf-8') as f:
            f.write(csv_content)
        with open('_test.csv', 'rb') as f:
            _, r = api(client, 'POST', '/api/order/import', data={'file': (f, '_test.csv')})
        os.remove('_test.csv')
        results.append(log_test('导入未知SKU应失败', not r['success'], str(r)))
        
        # 2. 数量非法
        csv_content = '''order_no,sku_code,qty
ORD998,SKU001,-5'''
        with open('_test.csv', 'w', encoding='utf-8') as f:
            f.write(csv_content)
        with open('_test.csv', 'rb') as f:
            _, r = api(client, 'POST', '/api/order/import', data={'file': (f, '_test.csv')})
        os.remove('_test.csv')
        results.append(log_test('导入非法数量应失败', not r['success'], str(r)))
        
        # 3. 库存不足生成波次
        csv_content = '''order_no,sku_code,qty
ORD997,SKU001,1000'''
        with open('_test.csv', 'w', encoding='utf-8') as f:
            f.write(csv_content)
        with open('_test.csv', 'rb') as f:
            _, r = api(client, 'POST', '/api/order/import', data={'file': (f, '_test.csv')})
        os.remove('_test.csv')
        
        _, r = api(client, 'POST', '/api/wave/generate', json={})
        results.append(log_test('库存不足生成波次应失败', not r['success'], str(r)))
        
        # 4. 短拣不填原因
        # 先创建一个新波次用于测试
        csv_content = '''order_no,sku_code,qty
ORD996,SKU001,2'''
        with open('_test.csv', 'w', encoding='utf-8') as f:
            f.write(csv_content)
        with open('_test.csv', 'rb') as f:
            _, r = api(client, 'POST', '/api/order/import', data={'file': (f, '_test.csv')})
        os.remove('_test.csv')
        
        _, r = api(client, 'POST', '/api/wave/generate', json={})
        wave_id = r['data']['id'] if r['success'] else None
        
        if wave_id:
            _, r = api(client, 'GET', f'/api/wave/{wave_id}')
            item = r['data']['items'][0]
            
            _, r = api(client, 'POST', f'/api/wave/item/{item["id"]}/pick', json={'picked_qty': 1})
            results.append(log_test('短拣不填原因应失败', not r['success'], str(r)))
            
            # 正常拣货后超拣
            _, r = api(client, 'POST', f'/api/wave/item/{item["id"]}/pick', json={
                'picked_qty': 2
            })
            _, r = api(client, 'POST', f'/api/wave/item/{item["id"]}/pick', json={
                'picked_qty': 1
            })
            results.append(log_test('超拣应失败', not r['success'], str(r)))
        
        # 5. 冻结库位测试
        _, r = api(client, 'POST', '/api/location', json={
            'location_code': 'FROZEN-01', 'sku_id': 1, 'available_qty': 100, 'frozen': True, 'priority': 1
        })
        
        # 先补充足够库存到非冻结库位
        _, r = api(client, 'PUT', '/api/location/1', json={'available_qty': 200})
        
        csv_content = '''order_no,sku_code,qty
ORD995,SKU001,50'''
        with open('_test.csv', 'w', encoding='utf-8') as f:
            f.write(csv_content)
        with open('_test.csv', 'rb') as f:
            _, r = api(client, 'POST', '/api/order/import', data={'file': (f, '_test.csv')})
        os.remove('_test.csv')
        
        # 获取刚才导入的订单ID
        _, r = api(client, 'GET', '/api/order?status=pending')
        pending_orders = [o for o in r['data'] if o['order_no'] == 'ORD995']
        
        if pending_orders:
            # 只针对这个订单生成波次
            _, r = api(client, 'POST', '/api/wave/generate', json={
                'order_ids': [pending_orders[0]['id']]
            })
            results.append(log_test('冻结库位不应被分配', r['success'], str(r)))
            
            if r['success']:
                _, r2 = api(client, 'GET', f'/api/wave/{r["data"]["id"]}')
                items = r2['data']['items']
                no_frozen = all('FROZEN' not in i['location_code'] for i in items)
                results.append(log_test('确认未使用冻结库位', no_frozen, str(items)))
        else:
            results.append(log_test('冻结库位测试', False, '未找到待处理订单'))
        
        return all(results)

def test_data_consistency():
    print('\n=== 数据一致性验证 ===')
    results = []
    
    client = app.test_client()
    
    with app.app_context():
        # 查询短拣记录
        _, r = api(client, 'GET', '/api/wave/1')
        items = r['data']['items']
        shorted_items = [i for i in items if i['shorted_qty'] > 0]
        results.append(log_test('短拣记录持久化', len(shorted_items) >= 1, str(shorted_items)))
        
        if shorted_items:
            results.append(log_test('短拣原因持久化', 
                shorted_items[0]['shorted_reason'] == '货架上只有2件', 
                str(shorted_items[0])))
        
        # 验证库存变动日志完整性
        _, r = api(client, 'GET', '/api/log/inventory')
        logs = r['data']
        results.append(log_test('库存变动日志完整', len(logs) >= 3, f'日志数: {len(logs)}'))
        
        # 验证波次状态（回滚后有一个pending行，所以是in_progress）
        _, r = api(client, 'GET', '/api/wave/1')
        results.append(log_test('波次状态正确', r['data']['status'] == 'in_progress', str(r['data'])))
        
        # 验证库存变动日志与实际库存一致（B-01-01只被拣货2件，从10变8）
        _, r = api(client, 'GET', '/api/location')
        locs = {l['location_code']: l for l in r['data']}
        results.append(log_test('库存一致性校验', 
            locs['B-01-01']['available_qty'] == 8, 
            str(locs)))
        
        return all(results)

def main():
    print('=' * 60)
    print('仓库拣货波次后端服务 - 端到端测试')
    print('=' * 60)
    
    init_test_db()
    
    all_passed = True
    tests = [
        test_full_flow,
        test_error_handling,
        test_data_consistency,
    ]
    
    for test in tests:
        try:
            if not test():
                all_passed = False
        except Exception as e:
            import traceback
            print(f'❌ 测试异常: {e}')
            traceback.print_exc()
            all_passed = False
    
    print('\n' + '=' * 60)
    if all_passed:
        print('✅ 所有测试通过！')
    else:
        print('❌ 部分测试失败')
    print('=' * 60)
    
    return all_passed

if __name__ == '__main__':
    sys.exit(0 if main() else 1)
