import sqlite3, os, io, uuid as _uuid, urllib.request, json as _json
from flask import Flask, request, jsonify, send_file, render_template, g
from datetime import datetime, date, timedelta

app = Flask(__name__)
DB_PATH = os.path.join(os.path.dirname(__file__), 'aurum.db')

# ─── DB HELPERS ───────────────────────────────────────────────
def get_db():
    db = getattr(g, '_database', None)
    if db is None:
        db = g._database = sqlite3.connect(DB_PATH)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA foreign_keys=ON")
    return db

@app.teardown_appcontext
def close_db(exc):
    db = getattr(g, '_database', None)
    if db: db.close()

def query(sql, args=(), one=False):
    cur = get_db().execute(sql, args)
    rv  = cur.fetchall()
    return (rv[0] if rv else None) if one else rv

def mutate(sql, args=()):
    db  = get_db()
    cur = db.execute(sql, args)
    db.commit()
    return cur.lastrowid

def rows2list(r): return [dict(x) for x in r]
def row2dict(r):  return dict(r) if r else None
def uid():        return _uuid.uuid4().hex[:10].upper()

def get_setting(key, default=''):
    row = query("SELECT value FROM settings WHERE key=?", (key,), one=True)
    return row['value'] if row else default

def next_invoice():
    prefix  = get_setting('invoice_prefix', 'INV')
    counter = int(get_setting('invoice_counter', '1000')) + 1
    mutate("UPDATE settings SET value=? WHERE key='invoice_counter'", (str(counter),))
    return f"{prefix}-{counter}"

# ─── INIT DB ──────────────────────────────────────────────────
def init_db():
    db = sqlite3.connect(DB_PATH)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript("""
    CREATE TABLE IF NOT EXISTS suppliers (
        id TEXT PRIMARY KEY, name TEXT NOT NULL, contact TEXT, phone TEXT,
        email TEXT, categories TEXT, city TEXT, notes TEXT,
        created_at TEXT DEFAULT (datetime('now'))
    );
    CREATE TABLE IF NOT EXISTS items (
        id TEXT PRIMARY KEY, name TEXT NOT NULL, sku TEXT UNIQUE,
        category TEXT, material TEXT, weight REAL DEFAULT 0, purity TEXT,
        cost REAL DEFAULT 0, price REAL DEFAULT 0, qty INTEGER DEFAULT 0,
        supplier_id TEXT, stones TEXT, cert TEXT, description TEXT,
        emoji TEXT DEFAULT '💎', is_old_gold INTEGER DEFAULT 0,
        created_at TEXT DEFAULT (datetime('now')),
        FOREIGN KEY(supplier_id) REFERENCES suppliers(id)
    );
    CREATE TABLE IF NOT EXISTS customers (
        id TEXT PRIMARY KEY, name TEXT NOT NULL, phone TEXT, email TEXT,
        address TEXT, birthday TEXT, anniversary TEXT, notes TEXT,
        total_spent REAL DEFAULT 0, chit_balance REAL DEFAULT 0,
        created_at TEXT DEFAULT (datetime('now'))
    );
    CREATE TABLE IF NOT EXISTS chit_funds (
        id TEXT PRIMARY KEY, customer_id TEXT NOT NULL, customer_name TEXT,
        amount REAL DEFAULT 0, description TEXT, chit_type TEXT DEFAULT 'credit',
        sale_id TEXT, created_at TEXT DEFAULT (datetime('now')),
        FOREIGN KEY(customer_id) REFERENCES customers(id)
    );
    CREATE TABLE IF NOT EXISTS sales (
        id TEXT PRIMARY KEY, invoice_no TEXT UNIQUE,
        customer_id TEXT, customer_name TEXT,
        discount REAL DEFAULT 0, subtotal REAL DEFAULT 0,
        tax REAL DEFAULT 0, total REAL DEFAULT 0,
        payment_method TEXT DEFAULT 'Cash',
        old_gold_weight REAL DEFAULT 0, old_gold_rate REAL DEFAULT 0,
        old_gold_value REAL DEFAULT 0, chit_amount REAL DEFAULT 0,
        gold_weight_sold REAL DEFAULT 0,
        notes TEXT, status TEXT DEFAULT 'Completed',
        sale_date TEXT DEFAULT (datetime('now')),
        created_at TEXT DEFAULT (datetime('now'))
    );
    CREATE TABLE IF NOT EXISTS sale_items (
        id TEXT PRIMARY KEY, sale_id TEXT NOT NULL,
        item_id TEXT, item_name TEXT, category TEXT, material TEXT,
        weight REAL DEFAULT 0, qty INTEGER DEFAULT 1,
        unit_price REAL DEFAULT 0, total_price REAL DEFAULT 0,
        FOREIGN KEY(sale_id) REFERENCES sales(id),
        FOREIGN KEY(item_id) REFERENCES items(id)
    );
    CREATE TABLE IF NOT EXISTS orders (
        id TEXT PRIMARY KEY, order_no TEXT UNIQUE,
        customer_id TEXT, customer_name TEXT,
        item_description TEXT, material TEXT DEFAULT '', weight_est REAL DEFAULT 0,
        advance REAL DEFAULT 0, total_est REAL DEFAULT 0,
        delivery_date TEXT, notes TEXT, status TEXT DEFAULT 'Pending',
        created_at TEXT DEFAULT (datetime('now')),
        FOREIGN KEY(customer_id) REFERENCES customers(id)
    );
    CREATE TABLE IF NOT EXISTS old_gold_inventory (
        id TEXT PRIMARY KEY, customer_id TEXT, customer_name TEXT,
        description TEXT, weight REAL DEFAULT 0, purity TEXT,
        rate_per_gram REAL DEFAULT 0, value REAL DEFAULT 0,
        sale_id TEXT, received_at TEXT DEFAULT (datetime('now'))
    );
    CREATE TABLE IF NOT EXISTS gold_stock_log (
        id TEXT PRIMARY KEY, entry_type TEXT NOT NULL,
        weight_kg REAL DEFAULT 0, description TEXT,
        reference_id TEXT, logged_at TEXT DEFAULT (datetime('now'))
    );
    CREATE TABLE IF NOT EXISTS restock_log (
        id TEXT PRIMARY KEY, item_id TEXT NOT NULL, item_name TEXT,
        qty_added INTEGER DEFAULT 0, qty_before INTEGER DEFAULT 0,
        qty_after INTEGER DEFAULT 0, cost_per_unit REAL DEFAULT 0,
        supplier_id TEXT, notes TEXT,
        restocked_at TEXT DEFAULT (datetime('now')),
        FOREIGN KEY(item_id) REFERENCES items(id)
    );
    CREATE TABLE IF NOT EXISTS gold_price_cache (
        date TEXT PRIMARY KEY, price_per_gram REAL,
        price_22k REAL, price_18k REAL, fetched_at TEXT, source TEXT
    );
    CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
    INSERT OR IGNORE INTO settings VALUES ('business_name','Aurum Jewellers');
    INSERT OR IGNORE INTO settings VALUES ('gst_number','27AABCU9603R1ZX');
    INSERT OR IGNORE INTO settings VALUES ('address','123, Gold Street, Mumbai - 400001');
    INSERT OR IGNORE INTO settings VALUES ('phone','+91 98765 43210');
    INSERT OR IGNORE INTO settings VALUES ('email','contact@aurum.in');
    INSERT OR IGNORE INTO settings VALUES ('low_stock_threshold','3');
    INSERT OR IGNORE INTO settings VALUES ('gst_rate','3');
    INSERT OR IGNORE INTO settings VALUES ('invoice_prefix','INV');
    INSERT OR IGNORE INTO settings VALUES ('invoice_counter','1000');
    INSERT OR IGNORE INTO settings VALUES ('gold_price_manual','7400');
    """)
    for col in [
        "ALTER TABLE customers ADD COLUMN chit_balance REAL DEFAULT 0",
        "ALTER TABLE sales ADD COLUMN chit_amount REAL DEFAULT 0",
        "ALTER TABLE sales ADD COLUMN gold_weight_sold REAL DEFAULT 0",
        "ALTER TABLE orders ADD COLUMN material TEXT DEFAULT ''",
        "ALTER TABLE orders ADD COLUMN weight_est REAL DEFAULT 0",
        "ALTER TABLE orders ADD COLUMN total_est REAL DEFAULT 0",
    ]:
        try: db.execute(col)
        except: pass
    db.commit()
    db.close()

# ═══════════════════════════════════════════════════════════════
# PAGES
# ═══════════════════════════════════════════════════════════════
@app.route('/')
def index():        return render_template('index.html')
@app.route('/bills')
def bills_page():   return render_template('bills.html')
@app.route('/reports')
def reports_page(): return render_template('reports.html')

# ═══════════════════════════════════════════════════════════════
# GOLD PRICE — live fetch with fallback
# ═══════════════════════════════════════════════════════════════
def _fetch_live_gold_price():
    try:
        req = urllib.request.Request(
            "https://data-asg.goldprice.org/dbXRates/INR",
            headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = _json.loads(resp.read())
        if 'items' in data and data['items']:
            price_oz_inr = float(data['items'][0].get('xauPrice', 0))
            if price_oz_inr > 0:
                return round(price_oz_inr / 31.1035, 2), 'goldprice.org'
    except Exception:
        pass
    return None, None

@app.route('/api/gold-price', methods=['GET'])
def get_gold_price():
    today   = str(date.today())
    refresh = request.args.get('refresh', '0') == '1'
    cached  = row2dict(query("SELECT * FROM gold_price_cache WHERE date=?", (today,), one=True))
    if cached and not refresh:
        cached['is_live'] = cached.get('source','') not in ('manual','manual_fallback')
        return jsonify(cached)

    live_price, source = _fetch_live_gold_price()
    manual = get_setting('gold_price_manual', '7400')

    if live_price and live_price > 100:
        p24 = live_price; src = source; is_live = True
    elif manual:
        p24 = float(manual); src = 'manual'; is_live = False
    else:
        p24 = 7400.0; src = 'manual_fallback'; is_live = False

    p22 = round(p24 * 22 / 24, 2)
    p18 = round(p24 * 18 / 24, 2)
    result = {'date':today,'price_per_gram':p24,'price_22k':p22,'price_18k':p18,
              'fetched_at':datetime.now().isoformat(),'source':src,'is_live':is_live}
    mutate("INSERT OR REPLACE INTO gold_price_cache(date,price_per_gram,price_22k,price_18k,fetched_at,source) VALUES(?,?,?,?,?,?)",
           (today,p24,p22,p18,result['fetched_at'],src))
    return jsonify(result)

@app.route('/api/gold-price', methods=['POST'])
def set_gold_price():
    price = float(request.json.get('price_per_gram', 0))
    if price <= 0: return jsonify({'error':'Price must be > 0'}), 400
    mutate("INSERT OR REPLACE INTO settings(key,value) VALUES('gold_price_manual',?)", (str(price),))
    mutate("DELETE FROM gold_price_cache WHERE date=?", (str(date.today()),))
    return jsonify({'status':'updated','price_per_gram':price})

# ═══════════════════════════════════════════════════════════════
# GOLD STOCK TRACKING
# ═══════════════════════════════════════════════════════════════
@app.route('/api/gold-stock', methods=['GET'])
def get_gold_stock():
    total_in_kg = query("SELECT COALESCE(SUM(weight_kg),0) as w FROM gold_stock_log WHERE entry_type='received'",one=True)['w']
    og_in_g     = query("SELECT COALESCE(SUM(weight),0) as w FROM old_gold_inventory",one=True)['w']
    sold_g      = query("SELECT COALESCE(SUM(gold_weight_sold),0) as w FROM sales",one=True)['w']
    net_kg      = total_in_kg + og_in_g/1000.0 - sold_g/1000.0

    month_in_kg = query("SELECT COALESCE(SUM(weight_kg),0) as w FROM gold_stock_log WHERE entry_type='received' AND strftime('%Y-%m',logged_at)=strftime('%Y-%m','now')",one=True)['w']
    month_og_g  = query("SELECT COALESCE(SUM(weight),0) as w FROM old_gold_inventory WHERE strftime('%Y-%m',received_at)=strftime('%Y-%m','now')",one=True)['w']
    month_sold_g= query("SELECT COALESCE(SUM(gold_weight_sold),0) as w FROM sales WHERE strftime('%Y-%m',sale_date)=strftime('%Y-%m','now')",one=True)['w']
    logs = rows2list(query("SELECT * FROM gold_stock_log ORDER BY logged_at DESC LIMIT 100"))

    return jsonify({
        'total_received_kg':round(total_in_kg,4), 'old_gold_in_kg':round(og_in_g/1000,4),
        'total_sold_kg':round(sold_g/1000,4),     'net_stock_kg':round(net_kg,4),
        'net_stock_g':round(net_kg*1000,2),
        'month_in_kg':round(month_in_kg,4),        'month_og_kg':round(month_og_g/1000,4),
        'month_sold_kg':round(month_sold_g/1000,4),'logs':logs
    })

@app.route('/api/gold-stock/receive', methods=['POST'])
def receive_gold_stock():
    d  = request.json
    wt = float(d.get('weight_kg', 0))
    if wt <= 0: return jsonify({'error':'weight_kg must be > 0'}), 400
    lid = uid()
    mutate("INSERT INTO gold_stock_log(id,entry_type,weight_kg,description,reference_id) VALUES(?,?,?,?,?)",
           (lid,'received',wt,d.get('description','Gold stock received'),d.get('reference_id','')))
    item_id = uid(); sku = f"GS-{lid[:5]}"
    mutate("""INSERT INTO items(id,name,sku,category,material,weight,purity,cost,price,qty,description,emoji,is_old_gold)
              VALUES(?,?,?,'Gold Stock','Gold 24K',?,?,?,?,1,?,?,0)""",
        (item_id,f"Gold Stock {wt*1000:.0f}g",sku,wt*1000,d.get('purity','24K'),
         d.get('cost_per_gram',0)*wt*1000,d.get('price_per_gram',0)*wt*1000,
         f"Received: {d.get('description','')}","🏅"))
    return jsonify({'status':'logged','id':lid,'weight_kg':wt})

# ═══════════════════════════════════════════════════════════════
# ITEMS
# ═══════════════════════════════════════════════════════════════
@app.route('/api/items', methods=['GET'])
def get_items():
    cat    = request.args.get('category','')
    mat    = request.args.get('material','')
    stock  = request.args.get('stock','')
    search = request.args.get('q','')
    thresh = int(get_setting('low_stock_threshold','3'))
    sql    = "SELECT i.*, s.name as supplier_name FROM items i LEFT JOIN suppliers s ON i.supplier_id=s.id WHERE 1=1"
    args   = []
    if cat:         sql += " AND i.category=?";             args.append(cat)
    if mat:         sql += " AND i.material=?";             args.append(mat)
    if stock=='in': sql += " AND i.qty>?";                  args.append(thresh)
    elif stock=='low': sql += " AND i.qty>0 AND i.qty<=?";  args.append(thresh)
    elif stock=='out': sql += " AND i.qty=0"
    if search:
        sql += " AND (i.name LIKE ? OR i.sku LIKE ? OR i.category LIKE ?)"; args += [f'%{search}%']*3
    sql += " ORDER BY i.created_at DESC"
    items = rows2list(query(sql, args))
    for i in items:
        i['is_low_stock'] = 0 < i['qty'] <= thresh
        i['is_out_stock'] = i['qty'] == 0
    return jsonify(items)

@app.route('/api/items', methods=['POST'])
def add_item():
    d = request.json; iid = uid(); cat = d.get('category','ITM')
    sku = d.get('sku','').strip() or f"{cat[:3].upper()}-{iid[:4]}"
    mutate("""INSERT INTO items(id,name,sku,category,material,weight,purity,cost,price,qty,
              supplier_id,stones,cert,description,emoji,is_old_gold) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (iid,d['name'],sku,cat,d.get('material'),d.get('weight',0),d.get('purity',''),
         d.get('cost',0),d.get('price',0),d.get('qty',0),
         d.get('supplier_id') or None,d.get('stones',''),d.get('cert',''),
         d.get('description',''),d.get('emoji','💎'),d.get('is_old_gold',0)))
    return jsonify({'id':iid,'status':'created'})

@app.route('/api/items/<iid>', methods=['PUT'])
def update_item(iid):
    d = request.json
    mutate("""UPDATE items SET name=?,sku=?,category=?,material=?,weight=?,purity=?,
              cost=?,price=?,qty=?,supplier_id=?,stones=?,cert=?,description=?,emoji=? WHERE id=?""",
        (d['name'],d.get('sku'),d.get('category'),d.get('material'),d.get('weight',0),
         d.get('purity',''),d.get('cost',0),d.get('price',0),d.get('qty',0),
         d.get('supplier_id') or None,d.get('stones',''),d.get('cert',''),
         d.get('description',''),d.get('emoji','💎'),iid))
    return jsonify({'status':'updated'})

@app.route('/api/items/<iid>', methods=['DELETE'])
def delete_item(iid):
    mutate("DELETE FROM items WHERE id=?",(iid,)); return jsonify({'status':'deleted'})

@app.route('/api/items/<iid>/restock', methods=['POST'])
def restock_item(iid):
    d = request.json; qty_add = int(d.get('qty_added',0))
    if qty_add <= 0: return jsonify({'error':'qty_added must be > 0'}),400
    item = row2dict(query("SELECT * FROM items WHERE id=?",(iid,),one=True))
    if not item: return jsonify({'error':'Not found'}),404
    q_bef,q_aft = item['qty'], item['qty']+qty_add
    mutate("UPDATE items SET qty=? WHERE id=?",(q_aft,iid))
    mutate("""INSERT INTO restock_log(id,item_id,item_name,qty_added,qty_before,qty_after,
              cost_per_unit,supplier_id,notes) VALUES(?,?,?,?,?,?,?,?,?)""",
        (uid(),iid,item['name'],qty_add,q_bef,q_aft,
         d.get('cost_per_unit',item['cost']),d.get('supplier_id') or item.get('supplier_id'),d.get('notes','')))
    return jsonify({'status':'restocked','qty_before':q_bef,'qty_after':q_aft})

@app.route('/api/restock-log', methods=['GET'])
def get_restock_log():
    return jsonify(rows2list(query(
        "SELECT r.*,s.name as supplier_name FROM restock_log r "
        "LEFT JOIN suppliers s ON r.supplier_id=s.id ORDER BY r.restocked_at DESC LIMIT 200")))

# ═══════════════════════════════════════════════════════════════
# CUSTOMERS
# ═══════════════════════════════════════════════════════════════
@app.route('/api/customers', methods=['GET'])
def get_customers():
    q = request.args.get('q','')
    sql = "SELECT * FROM customers WHERE name LIKE ? OR phone LIKE ? ORDER BY name" if q else "SELECT * FROM customers ORDER BY name"
    return jsonify(rows2list(query(sql,(f'%{q}%',f'%{q}%')) if q else query(sql)))

@app.route('/api/customers', methods=['POST'])
def add_customer():
    d = request.json; cid = uid()
    mutate("INSERT INTO customers(id,name,phone,email,address,birthday,anniversary,notes) VALUES(?,?,?,?,?,?,?,?)",
        (cid,d['name'],d.get('phone',''),d.get('email',''),d.get('address',''),
         d.get('birthday',''),d.get('anniversary',''),d.get('notes','')))
    return jsonify({'id':cid,'status':'created'})

@app.route('/api/customers/<cid>', methods=['DELETE'])
def delete_customer(cid):
    mutate("DELETE FROM customers WHERE id=?",(cid,)); return jsonify({'status':'deleted'})

@app.route('/api/customers/<cid>/chit', methods=['GET'])
def get_chit(cid):
    logs = rows2list(query("SELECT * FROM chit_funds WHERE customer_id=? ORDER BY created_at DESC",(cid,)))
    cust = row2dict(query("SELECT chit_balance FROM customers WHERE id=?",(cid,),one=True))
    return jsonify({'balance':cust['chit_balance'] if cust else 0,'logs':logs})

@app.route('/api/customers/<cid>/chit', methods=['POST'])
def add_chit(cid):
    d = request.json; amount = float(d.get('amount',0))
    if amount<=0: return jsonify({'error':'Amount must be > 0'}),400
    cust = row2dict(query("SELECT * FROM customers WHERE id=?",(cid,),one=True))
    if not cust: return jsonify({'error':'Not found'}),404
    mutate("INSERT INTO chit_funds(id,customer_id,customer_name,amount,description,chit_type) VALUES(?,?,?,?,?,?)",
        (uid(),cid,cust['name'],amount,d.get('description','Chit deposit'),'credit'))
    mutate("UPDATE customers SET chit_balance=chit_balance+? WHERE id=?",(amount,cid))
    return jsonify({'status':'credited','balance':float(cust['chit_balance'] or 0)+amount})

# ═══════════════════════════════════════════════════════════════
# SUPPLIERS
# ═══════════════════════════════════════════════════════════════
@app.route('/api/suppliers', methods=['GET'])
def get_suppliers():
    return jsonify(rows2list(query(
        "SELECT s.*,COUNT(i.id) as item_count FROM suppliers s "
        "LEFT JOIN items i ON i.supplier_id=s.id GROUP BY s.id ORDER BY s.name")))

@app.route('/api/suppliers', methods=['POST'])
def add_supplier():
    d = request.json; sid = uid()
    mutate("INSERT INTO suppliers(id,name,contact,phone,email,categories,city,notes) VALUES(?,?,?,?,?,?,?,?)",
        (sid,d['name'],d.get('contact',''),d.get('phone',''),d.get('email',''),
         d.get('categories',''),d.get('city',''),d.get('notes','')))
    return jsonify({'id':sid,'status':'created'})

@app.route('/api/suppliers/<sid>', methods=['DELETE'])
def delete_supplier(sid):
    mutate("DELETE FROM suppliers WHERE id=?",(sid,)); return jsonify({'status':'deleted'})

# ═══════════════════════════════════════════════════════════════
# SALES
# ═══════════════════════════════════════════════════════════════
@app.route('/api/sales', methods=['GET'])
def get_sales():
    d_from  = request.args.get('from','')
    d_to    = request.args.get('to','')
    d_exact = request.args.get('date','')
    limit   = int(request.args.get('limit',500))
    sql     = "SELECT s.*,GROUP_CONCAT(si.item_name||' x'||si.qty,', ') as items_summary FROM sales s LEFT JOIN sale_items si ON si.sale_id=s.id WHERE 1=1"
    args    = []
    if d_exact: sql += " AND date(s.sale_date)=?"; args.append(d_exact)
    if d_from:  sql += " AND date(s.sale_date)>=?"; args.append(d_from)
    if d_to:    sql += " AND date(s.sale_date)<=?"; args.append(d_to)
    sql += " GROUP BY s.id ORDER BY s.sale_date DESC LIMIT ?"; args.append(limit)
    return jsonify(rows2list(query(sql,args)))

@app.route('/api/sales/<sid>', methods=['GET'])
def get_sale(sid):
    sale = row2dict(query("SELECT * FROM sales WHERE id=?",(sid,),one=True))
    if not sale: return jsonify({'error':'Not found'}),404
    sale['items'] = rows2list(query("SELECT * FROM sale_items WHERE sale_id=?",(sid,)))
    return jsonify(sale)

@app.route('/api/sales', methods=['POST'])
def create_sale():
    d           = request.json
    sale_id     = uid(); inv_no = next_invoice()
    cart        = d.get('cart',[])
    discount    = float(d.get('discount',0))
    gst_rate    = float(get_setting('gst_rate','3'))
    og_weight   = float(d.get('old_gold_weight',0))
    og_rate     = float(d.get('old_gold_rate',0))
    og_value    = round(og_weight*og_rate,2)
    chit_amount = float(d.get('chit_amount',0))
    cust_id     = d.get('customer_id') or None

    subtotal = sum(c['price']*c['qty'] for c in cart)
    taxable  = subtotal*(1-discount/100)
    tax      = round(taxable*gst_rate/100,2)
    total    = max(0, round(taxable+tax-og_value-chit_amount))

    gold_wt_sold = 0.0
    for c in cart:
        ir = row2dict(query("SELECT weight,material FROM items WHERE id=?",(c['item_id'],),one=True))
        if ir and 'gold' in (ir.get('material','') or '').lower():
            gold_wt_sold += float(ir.get('weight',0))*c['qty']

    mutate("""INSERT INTO sales(id,invoice_no,customer_id,customer_name,discount,subtotal,tax,total,
              payment_method,old_gold_weight,old_gold_rate,old_gold_value,chit_amount,gold_weight_sold,
              notes,status,sale_date) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,datetime('now'))""",
        (sale_id,inv_no,cust_id,d.get('customer_name','Walk-in'),discount,round(subtotal,2),
         tax,total,d.get('payment_method','Cash'),og_weight,og_rate,og_value,
         chit_amount,gold_wt_sold,d.get('notes',''),'Completed'))

    for c in cart:
        ir = row2dict(query("SELECT * FROM items WHERE id=?",(c['item_id'],),one=True))
        mutate("""INSERT INTO sale_items(id,sale_id,item_id,item_name,category,material,weight,qty,unit_price,total_price)
                  VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (uid(),sale_id,c['item_id'],c['name'],
             ir['category'] if ir else '',ir['material'] if ir else '',
             ir['weight'] if ir else 0,c['qty'],c['price'],c['price']*c['qty']))
        mutate("UPDATE items SET qty=MAX(0,qty-?) WHERE id=?",(c['qty'],c['item_id']))

    if cust_id:
        mutate("UPDATE customers SET total_spent=total_spent+? WHERE id=?",(total,cust_id))
        if chit_amount>0:
            mutate("UPDATE customers SET chit_balance=MAX(0,chit_balance-?) WHERE id=?",(chit_amount,cust_id))
            mutate("INSERT INTO chit_funds(id,customer_id,customer_name,amount,description,chit_type,sale_id) VALUES(?,?,?,?,?,?,?)",
                (uid(),cust_id,d.get('customer_name',''),chit_amount,f'Redeemed against {inv_no}','debit',sale_id))

    if og_weight>0:
        og_id = uid()
        mutate("""INSERT INTO old_gold_inventory(id,customer_id,customer_name,description,weight,purity,rate_per_gram,value,sale_id)
                  VALUES(?,?,?,?,?,?,?,?,?)""",
            (og_id,cust_id,d.get('customer_name','Walk-in'),
             d.get('old_gold_desc','Old Gold Received'),
             og_weight,d.get('old_gold_purity',''),og_rate,og_value,sale_id))
        # Add to inventory (gold tracking)
        mutate("""INSERT INTO items(id,name,sku,category,material,weight,purity,cost,price,qty,description,emoji,is_old_gold)
                  VALUES(?,?,?,'Old Gold','Old Gold',?,?,?,?,1,?,?,1)""",
            (uid(),f"Old Gold - {og_weight}g",f"OG-{og_id[:5]}",
             og_weight,d.get('old_gold_purity',''),og_value,round(og_value*1.1,2),
             f"Rcvd from {d.get('customer_name','?')} vs {inv_no}",'🥇'))
        mutate("INSERT INTO gold_stock_log(id,entry_type,weight_kg,description,reference_id) VALUES(?,?,?,?,?)",
            (uid(),'old_gold_in',og_weight/1000.0,
             f"Old gold from {d.get('customer_name','Customer')}",sale_id))

    return jsonify({'id':sale_id,'invoice_no':inv_no,'total':total,'status':'created'})

# ═══════════════════════════════════════════════════════════════
# ORDERS
# ═══════════════════════════════════════════════════════════════
@app.route('/api/orders', methods=['GET'])
def get_orders():
    status = request.args.get('status','')
    sql = "SELECT * FROM orders WHERE status=? ORDER BY created_at DESC" if status else "SELECT * FROM orders ORDER BY created_at DESC"
    return jsonify(rows2list(query(sql,(status,)) if status else query(sql)))

@app.route('/api/orders', methods=['POST'])
def add_order():
    d = request.json; oid = uid()
    count = query("SELECT COUNT(*) as c FROM orders",one=True)['c']
    order_no = f"ORD-{str(count+1).zfill(3)}"
    mutate("""INSERT INTO orders(id,order_no,customer_id,customer_name,item_description,material,
              weight_est,advance,total_est,delivery_date,notes,status) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
        (oid,order_no,d.get('customer_id') or None,d.get('customer_name','Walk-in'),
         d['item_description'],d.get('material',''),d.get('weight_est',0),
         d.get('advance',0),d.get('total_est',0),d.get('delivery_date',''),d.get('notes',''),'Pending'))
    return jsonify({'id':oid,'order_no':order_no,'status':'created'})

@app.route('/api/orders/<oid>/status', methods=['PUT'])
def update_order_status(oid):
    mutate("UPDATE orders SET status=? WHERE id=?",(request.json['status'],oid))
    return jsonify({'status':'updated'})

# ═══════════════════════════════════════════════════════════════
# OLD GOLD & STATS
# ═══════════════════════════════════════════════════════════════
@app.route('/api/old-gold', methods=['GET'])
def get_old_gold():
    return jsonify(rows2list(query("SELECT * FROM old_gold_inventory ORDER BY received_at DESC")))

@app.route('/api/stats', methods=['GET'])
def get_stats():
    thresh   = int(get_setting('low_stock_threshold','3'))
    t_items  = query("SELECT COUNT(*) as c FROM items WHERE is_old_gold=0",one=True)['c']
    t_val    = query("SELECT COALESCE(SUM(price*qty),0) as v FROM items",one=True)['v']
    low_stk  = query("SELECT COUNT(*) as c FROM items WHERE qty>0 AND qty<=? AND is_old_gold=0",(thresh,),one=True)['c']
    out_stk  = query("SELECT COUNT(*) as c FROM items WHERE qty=0 AND is_old_gold=0",one=True)['c']
    mo_rev   = query("SELECT COALESCE(SUM(total),0) as v FROM sales WHERE strftime('%Y-%m',sale_date)=strftime('%Y-%m','now')",one=True)['v']
    t_sales  = query("SELECT COUNT(*) as c FROM sales",one=True)['c']
    pend_ord = query("SELECT COUNT(*) as c FROM orders WHERE status='Pending'",one=True)['c']
    monthly  = rows2list(query("SELECT strftime('%Y-%m',sale_date) as month,SUM(total) as revenue,COUNT(*) as count FROM sales GROUP BY month ORDER BY month DESC LIMIT 6"))
    cat_dist = rows2list(query("SELECT category,COUNT(*) as count FROM items WHERE is_old_gold=0 GROUP BY category"))
    low_items= rows2list(query("SELECT id,name,qty,category,emoji,sku FROM items WHERE qty<=? AND is_old_gold=0 ORDER BY qty",(thresh,)))
    recent   = rows2list(query("SELECT s.invoice_no,s.customer_name,s.total,s.sale_date,s.status,GROUP_CONCAT(si.item_name,', ') as items FROM sales s LEFT JOIN sale_items si ON si.sale_id=s.id GROUP BY s.id ORDER BY s.sale_date DESC LIMIT 5"))
    in_kg    = query("SELECT COALESCE(SUM(weight_kg),0) as w FROM gold_stock_log WHERE entry_type='received'",one=True)['w']
    og_g     = query("SELECT COALESCE(SUM(weight),0) as w FROM old_gold_inventory",one=True)['w']
    sold_g   = query("SELECT COALESCE(SUM(gold_weight_sold),0) as w FROM sales",one=True)['w']
    return jsonify({
        'total_items':t_items,'total_value':t_val,'low_stock':low_stk,'out_stock':out_stk,
        'month_revenue':mo_rev,'total_sales':t_sales,'pending_orders':pend_ord,
        'monthly_revenue':monthly,'category_distribution':cat_dist,
        'low_stock_items':low_items,'recent_sales':recent,
        'net_gold_kg':round(in_kg+og_g/1000-sold_g/1000,3),
        'total_gold_in_kg':round(in_kg,3),'gold_sold_kg':round(sold_g/1000,3)
    })

# ═══════════════════════════════════════════════════════════════
# SETTINGS
# ═══════════════════════════════════════════════════════════════
@app.route('/api/settings', methods=['GET'])
def get_settings():
    return jsonify({r['key']:r['value'] for r in query("SELECT key,value FROM settings")})

@app.route('/api/settings', methods=['PUT'])
def update_settings():
    for k,v in request.json.items():
        mutate("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)",(k,str(v)))
    return jsonify({'status':'updated'})

# ═══════════════════════════════════════════════════════════════
# REPORTS — JSON summary
# ═══════════════════════════════════════════════════════════════
@app.route('/api/reports/summary', methods=['GET'])
def report_summary():
    d_from = request.args.get('from', str(date.today()))
    d_to   = request.args.get('to',   str(date.today()))
    sales  = rows2list(query(
        "SELECT s.*,GROUP_CONCAT(si.item_name||' x'||si.qty,', ') as items_list "
        "FROM sales s LEFT JOIN sale_items si ON si.sale_id=s.id "
        "WHERE date(s.sale_date)>=? AND date(s.sale_date)<=? GROUP BY s.id ORDER BY s.sale_date",
        (d_from,d_to)))
    sis    = rows2list(query(
        "SELECT si.qty FROM sale_items si JOIN sales s ON s.id=si.sale_id "
        "WHERE date(s.sale_date)>=? AND date(s.sale_date)<=?",(d_from,d_to)))
    og     = rows2list(query(
        "SELECT * FROM old_gold_inventory WHERE date(received_at)>=? AND date(received_at)<=?",(d_from,d_to)))
    chit   = rows2list(query(
        "SELECT cf.*,c.name as cname FROM chit_funds cf LEFT JOIN customers c ON c.id=cf.customer_id "
        "WHERE date(cf.created_at)>=? AND date(cf.created_at)<=?",(d_from,d_to)))
    restock= rows2list(query(
        "SELECT r.*,sup.name as supplier_name FROM restock_log r LEFT JOIN suppliers sup ON r.supplier_id=sup.id "
        "WHERE date(r.restocked_at)>=? AND date(r.restocked_at)<=?",(d_from,d_to)))
    thresh = int(get_setting('low_stock_threshold','3'))
    low    = rows2list(query("SELECT name,sku,qty,category FROM items WHERE qty<=? AND is_old_gold=0 ORDER BY qty",(thresh,)))
    return jsonify({
        'from':d_from,'to':d_to,'sales':sales,'old_gold':og,'chit':chit,
        'restock':restock,'low_stock':low,
        'total_revenue':sum(s['total'] for s in sales),
        'total_tax':sum(s['tax'] for s in sales),
        'items_sold':sum(r['qty'] for r in sis),
        'total_og':sum(float(o['value'] or 0) for o in og),
        'total_chit':sum(float(c['amount'] or 0) for c in chit if c['chit_type']=='debit'),
    })

# ═══════════════════════════════════════════════════════════════
# PDF HELPERS
# ═══════════════════════════════════════════════════════════════
def get_colors():
    from reportlab.lib import colors
    return {
        'GOLD':  colors.HexColor('#B8860B'), 'GOLD_L':colors.HexColor('#DAA520'),
        'DARK':  colors.HexColor('#1A1A2E'), 'DARK2': colors.HexColor('#16213E'),
        'GRAY':  colors.HexColor('#555555'), 'LGRAY': colors.HexColor('#999999'),
        'WHITE': colors.white,               'GREEN': colors.HexColor('#1B5E20'),
        'RED':   colors.HexColor('#B71C1C'), 'LITE':  colors.HexColor('#F8F8F8'),
        'LINE':  colors.HexColor('#DDDDDD'), 'ACCENT':colors.HexColor('#0D47A1'),
    }

def RL(text, size=9, color=None, bold=False, align='left', italic=False):
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib import colors as rc
    from reportlab.lib.enums import TA_LEFT,TA_CENTER,TA_RIGHT
    from reportlab.platypus import Paragraph
    if color is None: color = rc.HexColor('#1A1A1A')
    fn = 'Helvetica-Bold' if bold else 'Helvetica'
    al = {'center':TA_CENTER,'right':TA_RIGHT}.get(align,TA_LEFT)
    return Paragraph(str(text), ParagraphStyle('_',fontName=fn,fontSize=size,textColor=color,alignment=al,leading=size*1.35))

# ═══════════════════════════════════════════════════════════════
# INVOICE PDF — professional commercial design
# ═══════════════════════════════════════════════════════════════
@app.route('/api/sales/<sale_id>/bill', methods=['GET'])
def generate_bill(sale_id):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Spacer
    from reportlab.lib import colors as rc
    from reportlab.platypus import Table as TBL, TableStyle as TS

    sale  = row2dict(query("SELECT * FROM sales WHERE id=?",(sale_id,),one=True))
    if not sale: return jsonify({'error':'Not found'}),404
    items = rows2list(query("SELECT * FROM sale_items WHERE sale_id=?",(sale_id,)))
    biz   = {r['key']:r['value'] for r in query("SELECT key,value FROM settings")}
    C     = get_colors()
    W=210*mm; L=18*mm; IW=W-2*L

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf,pagesize=A4,topMargin=0,bottomMargin=15*mm,leftMargin=0,rightMargin=0)
    story = []

    # ── HEADER BAND ──────────────────────────────────────────
    hdr = TBL([[
        TBL([[RL(biz.get('business_name','Aurum Jewellers'),size=20,color=C['WHITE'],bold=True)],
             [RL(biz.get('address',''),size=7,color=rc.HexColor('#AAAAAA'))],
             [RL(f"Ph: {biz.get('phone','')}   GST: {biz.get('gst_number','')}",size=7,color=rc.HexColor('#AAAAAA'))]],
            colWidths=[IW*0.55]),
        TBL([[RL('TAX INVOICE',size=16,color=C['GOLD_L'],bold=True,align='right')],
             [RL(f"Invoice: {sale.get('invoice_no','')}",size=9,color=C['WHITE'],bold=True,align='right')],
             [RL(f"Date: {(sale.get('sale_date') or str(date.today()))[:10]}",size=9,color=rc.HexColor('#CCCCCC'),align='right')]],
            colWidths=[IW*0.45]),
    ]],colWidths=[IW*0.55+L,IW*0.45+L])
    hdr.setStyle(TS([('BACKGROUND',(0,0),(-1,-1),C['DARK']),
        ('TOPPADDING',(0,0),(-1,-1),18),('BOTTOMPADDING',(0,0),(-1,-1),18),
        ('LEFTPADDING',(0,0),(0,-1),L),('RIGHTPADDING',(-1,0),(-1,-1),L),('VALIGN',(0,0),(-1,-1),'MIDDLE')]))
    story.append(hdr)
    stripe = TBL([[''],['']],colWidths=[W])
    stripe.setStyle(TS([('BACKGROUND',(0,0),(0,0),C['GOLD']),('TOPPADDING',(0,0),(0,0),2),('BOTTOMPADDING',(0,0),(0,0),2),
                        ('BACKGROUND',(0,1),(0,1),C['DARK2']),('TOPPADDING',(0,1),(0,1),1),('BOTTOMPADDING',(0,1),(0,1),1)]))
    story.append(stripe)
    story.append(Spacer(1,8*mm))

    # ── BILL TO ──────────────────────────────────────────────
    bill_to = TBL([
        [RL('BILL TO',size=7,color=C['LGRAY'],bold=True),'',RL('PAYMENT',size=7,color=C['LGRAY'],bold=True),''],
        [RL(sale.get('customer_name','Walk-in'),size=13,bold=True,color=C['DARK']),'',
         RL(sale.get('payment_method','Cash'),size=11,bold=True,color=C['ACCENT']),''],
    ],colWidths=[IW*0.38,IW*0.12,IW*0.3,IW*0.2])
    bill_to.setStyle(TS([('LEFTPADDING',(0,0),(-1,-1),0),('RIGHTPADDING',(0,0),(-1,-1),0),
                         ('TOPPADDING',(0,0),(-1,-1),2),('BOTTOMPADDING',(0,0),(-1,-1),2)]))
    wrap = TBL([[bill_to]],colWidths=[IW])
    wrap.setStyle(TS([('LEFTPADDING',(0,0),(-1,-1),L),('RIGHTPADDING',(0,0),(-1,-1),L)]))
    story.append(wrap)
    story.append(Spacer(1,6*mm))

    # ── ITEMS TABLE ──────────────────────────────────────────
    col_w = [L,IW*0.36,IW*0.14,IW*0.12,IW*0.10,IW*0.12,IW*0.16,L]
    thead = ['',RL('DESCRIPTION',size=8,color=C['WHITE'],bold=True),
             RL('CATEGORY',size=8,color=C['WHITE'],bold=True),
             RL('MATERIAL',size=8,color=C['WHITE'],bold=True),
             RL('WEIGHT',size=8,color=C['WHITE'],bold=True,align='right'),
             RL('QTY',size=8,color=C['WHITE'],bold=True,align='right'),
             RL('AMOUNT',size=8,color=C['WHITE'],bold=True,align='right'),'']
    tdata = [thead]
    for i,it in enumerate(items):
        tdata.append(['',RL(f"<b>{it['item_name']}</b>",size=9,color=C['DARK']),
                       RL(it.get('category',''),size=8,color=C['GRAY']),
                       RL(it.get('material',''),size=8,color=C['GRAY']),
                       RL(f"{it.get('weight',0)}g",size=8,align='right'),
                       RL(str(it.get('qty',1)),size=8,align='right'),
                       RL(f"Rs.{it['total_price']:,.0f}",size=9,bold=True,align='right'),''])
    itbl = TBL(tdata,colWidths=col_w)
    style=[('BACKGROUND',(0,0),(-1,0),C['DARK2']),
           ('TOPPADDING',(0,0),(-1,-1),8),('BOTTOMPADDING',(0,0),(-1,-1),8),
           ('LEFTPADDING',(0,0),(-1,-1),4),('RIGHTPADDING',(0,0),(-1,-1),4),
           ('VALIGN',(0,0),(-1,-1),'MIDDLE'),('LINEBELOW',(1,-1),(-2,-1),1,C['GOLD'])]
    for i in range(1,len(tdata)):
        style.append(('BACKGROUND',(0,i),(-1,i),C['LITE'] if i%2==1 else C['WHITE']))
    itbl.setStyle(TS(style))
    story.append(itbl)
    story.append(Spacer(1,4*mm))

    # ── TOTALS ───────────────────────────────────────────────
    disc_amt=float(sale['subtotal'])*float(sale['discount'])/100
    trows=[]
    trows.append(['','',RL('Subtotal',size=9,color=C['GRAY']),RL(f"Rs.{float(sale['subtotal']):,.0f}",size=9,align='right'),''])
    if float(sale['discount'])>0:
        trows.append(['','',RL(f"Discount ({float(sale['discount']):.0f}%)",size=9,color=C['GRAY']),RL(f"- Rs.{disc_amt:,.0f}",size=9,align='right'),''])
    if float(sale.get('old_gold_value',0) or 0)>0:
        trows.append(['','',RL(f"Old Gold ({sale.get('old_gold_weight',0)}g @ Rs.{float(sale.get('old_gold_rate',0) or 0):,.0f}/g)",size=9,color=C['RED']),
                       RL(f"- Rs.{float(sale.get('old_gold_value',0) or 0):,.0f}",size=9,color=C['RED'],align='right'),''])
    if float(sale.get('chit_amount',0) or 0)>0:
        trows.append(['','',RL("Chit Fund Redemption",size=9,color=C['GREEN']),
                       RL(f"- Rs.{float(sale.get('chit_amount',0) or 0):,.0f}",size=9,color=C['GREEN'],align='right'),''])
    trows.append(['','',RL(f"GST @ {get_setting('gst_rate','3')}%",size=9,color=C['GRAY']),
                   RL(f"Rs.{float(sale['tax']):,.0f}",size=9,align='right'),''])
    trows.append(['','',RL('TOTAL AMOUNT',size=12,bold=True,color=C['DARK2']),
                   RL(f"Rs.{float(sale['total']):,.0f}",size=12,bold=True,color=C['DARK2'],align='right'),''])
    ttbl=TBL(trows,colWidths=[L,IW*0.5,IW*0.25,IW*0.25,L])
    ttbl.setStyle(TS([('TOPPADDING',(0,0),(-1,-1),4),('BOTTOMPADDING',(0,0),(-1,-1),4),
                      ('LINEABOVE',(2,-1),(3,-1),1.5,C['GOLD']),
                      ('BACKGROUND',(2,-1),(3,-1),rc.HexColor('#FFFDE7'))]))
    story.append(ttbl)
    story.append(Spacer(1,8*mm))

    # ── FOOTER ───────────────────────────────────────────────
    foot=TBL([[RL('Thank you for your business!',size=8,color=C['LGRAY']),
               RL(f"Computer generated invoice — {biz.get('email','')}",size=7,color=C['LGRAY'],align='right')]],
             colWidths=[IW*0.5+L,IW*0.5+L])
    foot.setStyle(TS([('LINEABOVE',(0,0),(-1,0),0.5,C['LINE']),('TOPPADDING',(0,0),(-1,-1),0),
                      ('LEFTPADDING',(0,0),(0,-1),L),('RIGHTPADDING',(-1,0),(-1,-1),L)]))
    story.append(foot)
    doc.build(story)
    buf.seek(0)
    return send_file(buf,mimetype='application/pdf',as_attachment=True,
                     download_name=f"Invoice-{sale.get('invoice_no','bill')}.pdf")

# ═══════════════════════════════════════════════════════════════
# REPORT PDF
# ═══════════════════════════════════════════════════════════════
@app.route('/api/reports/pdf', methods=['GET'])
def report_pdf():
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Spacer
    from reportlab.lib import colors as rc
    from reportlab.platypus import Table as TBL, TableStyle as TS

    d_from = request.args.get('from', str(date.today()))
    d_to   = request.args.get('to',   str(date.today()))
    rtype  = request.args.get('type', 'custom')
    biz    = {r['key']:r['value'] for r in query("SELECT key,value FROM settings")}
    C      = get_colors()
    thresh = int(biz.get('low_stock_threshold','3'))

    sales   = rows2list(query("SELECT s.*,GROUP_CONCAT(si.item_name||' x'||si.qty,', ') as items_list FROM sales s LEFT JOIN sale_items si ON si.sale_id=s.id WHERE date(s.sale_date)>=? AND date(s.sale_date)<=? GROUP BY s.id ORDER BY s.sale_date",(d_from,d_to)))
    sis     = rows2list(query("SELECT si.qty FROM sale_items si JOIN sales s ON s.id=si.sale_id WHERE date(s.sale_date)>=? AND date(s.sale_date)<=?",(d_from,d_to)))
    og      = rows2list(query("SELECT * FROM old_gold_inventory WHERE date(received_at)>=? AND date(received_at)<=?",(d_from,d_to)))
    restock = rows2list(query("SELECT r.*,sup.name as supplier_name FROM restock_log r LEFT JOIN suppliers sup ON r.supplier_id=sup.id WHERE date(r.restocked_at)>=? AND date(r.restocked_at)<=?",(d_from,d_to)))
    low     = rows2list(query("SELECT name,sku,qty,category FROM items WHERE qty<=? AND is_old_gold=0 ORDER BY qty",(thresh,)))

    total_rev=sum(s['total'] for s in sales); total_tax=sum(s['tax'] for s in sales)
    total_og=sum(float(o['value'] or 0) for o in og); items_sold=sum(r['qty'] for r in sis)
    rs_units=sum(r['qty_added'] for r in restock)

    W=210*mm; L=18*mm; IW=W-2*L
    buf=io.BytesIO()
    doc=SimpleDocTemplate(buf,pagesize=A4,topMargin=0,bottomMargin=15*mm,leftMargin=0,rightMargin=0)
    story=[]
    type_labels={'daily':'DAILY','weekly':'WEEKLY','monthly':'MONTHLY','custom':'STATEMENT'}

    # Header
    hdr=TBL([[TBL([[RL(biz.get('business_name','Aurum Jewellers'),size=18,color=C['WHITE'],bold=True)],
                   [RL(biz.get('address',''),size=7,color=rc.HexColor('#AAAAAA'))],
                   [RL(f"GST: {biz.get('gst_number','')}  Ph: {biz.get('phone','')}",size=7,color=rc.HexColor('#AAAAAA'))]],colWidths=[IW*0.55]),
              TBL([[RL(f"{type_labels.get(rtype,'STATEMENT')} REPORT",size=14,color=C['GOLD_L'],bold=True,align='right')],
                   [RL(f"Period: {d_from}  to  {d_to}",size=9,color=C['WHITE'],align='right')],
                   [RL(f"Generated: {datetime.now().strftime('%d %b %Y %H:%M')}",size=7,color=rc.HexColor('#AAAAAA'),align='right')]],colWidths=[IW*0.45])]],
             colWidths=[IW*0.55+L,IW*0.45+L])
    hdr.setStyle(TS([('BACKGROUND',(0,0),(-1,-1),C['DARK']),('TOPPADDING',(0,0),(-1,-1),18),('BOTTOMPADDING',(0,0),(-1,-1),18),('LEFTPADDING',(0,0),(0,-1),L),('RIGHTPADDING',(-1,0),(-1,-1),L),('VALIGN',(0,0),(-1,-1),'MIDDLE')]))
    story.append(hdr)
    stripe=TBL([[''],['']],colWidths=[W])
    stripe.setStyle(TS([('BACKGROUND',(0,0),(0,0),C['GOLD']),('TOPPADDING',(0,0),(0,0),2),('BOTTOMPADDING',(0,0),(0,0),2),('BACKGROUND',(0,1),(0,1),C['DARK2']),('TOPPADDING',(0,1),(0,1),1),('BOTTOMPADDING',(0,1),(0,1),1)]))
    story+=[stripe,Spacer(1,6*mm)]

    # KPI Band
    kpis=[('REVENUE',f"Rs.{total_rev:,.0f}"),('TRANSACTIONS',str(len(sales))),
          ('ITEMS SOLD',str(items_sold)),('GST',f"Rs.{total_tax:,.0f}"),
          ('OLD GOLD',f"Rs.{total_og:,.0f}"),('RESTOCKED',f"{rs_units} pcs")]
    kl=TBL([[RL(k[0],size=7,color=C['LGRAY'],bold=True,align='center') for k in kpis]],colWidths=[IW/6]*6)
    kv=TBL([[RL(k[1],size=13,bold=True,align='center') for k in kpis]],colWidths=[IW/6]*6)
    kl.setStyle(TS([('BACKGROUND',(0,0),(-1,-1),rc.HexColor('#F0F0F0')),('TOPPADDING',(0,0),(-1,-1),6),('BOTTOMPADDING',(0,0),(-1,-1),4),('LINEAFTER',(0,0),(4,-1),0.5,C['LINE'])]))
    kv.setStyle(TS([('BACKGROUND',(0,0),(-1,-1),C['WHITE']),('TOPPADDING',(0,0),(-1,-1),8),('BOTTOMPADDING',(0,0),(-1,-1),8),('LINEAFTER',(0,0),(4,-1),0.5,C['LINE']),('BOX',(0,0),(-1,-1),0.5,C['LINE'])]))
    kw=TBL([[kl],[kv]],colWidths=[IW]); ow=TBL([[kw]],colWidths=[IW])
    ow.setStyle(TS([('LEFTPADDING',(0,0),(-1,-1),L),('RIGHTPADDING',(0,0),(-1,-1),L)]))
    story+=[ow,Spacer(1,7*mm)]

    def sec_title(text,color=None):
        c=color or C['DARK2']
        t=TBL([[RL(text,size=10,bold=True,color=C['WHITE'])]],colWidths=[IW])
        t.setStyle(TS([('BACKGROUND',(0,0),(-1,-1),c),('TOPPADDING',(0,0),(-1,-1),6),('BOTTOMPADDING',(0,0),(-1,-1),6),('LEFTPADDING',(0,0),(-1,-1),L),('RIGHTPADDING',(0,0),(-1,-1),L)]))
        return t

    def dtbl(hdrs,rows_data,col_widths):
        th=[RL(h,size=8,color=C['WHITE'],bold=True) for h in hdrs]
        t=TBL([th]+rows_data,colWidths=col_widths)
        s=[('BACKGROUND',(0,0),(-1,0),rc.HexColor('#37474F')),
           ('TOPPADDING',(0,0),(-1,-1),5),('BOTTOMPADDING',(0,0),(-1,-1),5),
           ('LEFTPADDING',(0,0),(-1,-1),5),('RIGHTPADDING',(0,0),(-1,-1),5),
           ('BOX',(0,0),(-1,-1),0.5,C['LINE'])]
        for i in range(1,len(rows_data)+1):
            s.append(('BACKGROUND',(0,i),(-1,i),C['LITE'] if i%2==1 else C['WHITE']))
        t.setStyle(TS(s))
        w=TBL([[t]],colWidths=[IW+2*L])
        w.setStyle(TS([('LEFTPADDING',(0,0),(-1,-1),L),('RIGHTPADDING',(0,0),(-1,-1),L)]))
        return w

    # Sales
    story+=[sec_title('SALES TRANSACTIONS'),Spacer(1,2*mm)]
    if sales:
        rows=[]
        for s in sales:
            rows.append([RL(s['invoice_no'] or '',size=8),RL(s['customer_name'] or 'Walk-in',size=8),
                          RL((s['items_list'] or '')[:35],size=7),
                          RL(f"{float(s['discount']):.0f}%",size=8,align='right'),
                          RL(f"Rs.{float(s.get('chit_amount',0) or 0):,.0f}",size=8,align='right'),
                          RL(f"Rs.{float(s.get('old_gold_value',0) or 0):,.0f}",size=8,align='right'),
                          RL(f"Rs.{float(s['total']):,.0f}",size=8,bold=True,align='right'),
                          RL(s['payment_method'] or '',size=7)])
        rows.append([RL(''),RL(''),RL(''),RL(''),RL(''),RL('TOTAL',size=9,bold=True,align='right'),
                     RL(f"Rs.{total_rev:,.0f}",size=9,bold=True,align='right'),RL('')])
        story+=[dtbl(['Invoice','Customer','Items','Disc','Chit','Old Gold','Total','Pay'],rows,
                      [20*mm,26*mm,38*mm,9*mm,18*mm,18*mm,22*mm,14*mm]),Spacer(1,6*mm)]
    else:
        story.append(Spacer(1,4*mm))

    if restock:
        story+=[sec_title('RESTOCK ACTIVITY'),Spacer(1,2*mm)]
        rows=[[RL(r['item_name'],size=8),RL(r.get('supplier_name','') or '',size=8),
               RL(str(r['qty_before']),size=8,align='right'),RL(f"+{r['qty_added']}",size=8,bold=True,align='right'),
               RL(str(r['qty_after']),size=8,align='right'),RL(f"Rs.{float(r.get('cost_per_unit',0) or 0):,.0f}",size=8,align='right'),
               RL(r.get('notes','') or '',size=7)] for r in restock]
        story+=[dtbl(['Item','Supplier','Before','+Added','After','Cost/Unit','Notes'],rows,
                      [46*mm,32*mm,14*mm,14*mm,14*mm,20*mm,25*mm]),Spacer(1,6*mm)]

    if og:
        story+=[sec_title('OLD GOLD RECEIVED'),Spacer(1,2*mm)]
        rows=[[RL(o['customer_name'],size=8),RL(o['description'],size=8),
               RL(f"{o['weight']}g",size=8,align='right'),RL(o.get('purity','') or '',size=8),
               RL(f"Rs.{float(o['rate_per_gram'] or 0):,.0f}",size=8,align='right'),
               RL(f"Rs.{float(o['value'] or 0):,.0f}",size=8,bold=True,align='right')] for o in og]
        story+=[dtbl(['Customer','Description','Weight','Purity','Rate/g','Value'],rows,
                      [36*mm,46*mm,18*mm,16*mm,24*mm,25*mm]),Spacer(1,6*mm)]

    if low:
        story+=[sec_title('LOW STOCK ALERTS',color=rc.HexColor('#B71C1C')),Spacer(1,2*mm)]
        rows=[[RL(it['sku'],size=8),RL(it['name'],size=8),RL(it['category'],size=8),
               RL('OUT OF STOCK' if it['qty']==0 else str(it['qty']),size=8,bold=True,
                  color=rc.HexColor('#B71C1C') if it['qty']==0 else rc.HexColor('#E65100'))] for it in low]
        story+=[dtbl(['SKU','Item Name','Category','Stock'],rows,[24*mm,80*mm,32*mm,29*mm]),Spacer(1,6*mm)]

    foot=TBL([[RL(f"{biz.get('business_name','')}  |  {biz.get('address','')}",size=7,color=C['LGRAY']),
               RL(f"Report generated {datetime.now().strftime('%d %b %Y %H:%M')}",size=7,color=C['LGRAY'],align='right')]],
             colWidths=[IW*0.6+L,IW*0.4+L])
    foot.setStyle(TS([('LINEABOVE',(0,0),(-1,0),0.5,C['LINE']),('TOPPADDING',(0,0),(-1,-1),6)]))
    story.append(foot)
    doc.build(story)
    buf.seek(0)
    label={'daily':'Daily','weekly':'Weekly','monthly':'Monthly','custom':'Statement'}.get(rtype,'Report')
    return send_file(buf,mimetype='application/pdf',as_attachment=True,
                     download_name=f"Aurum-{label}-{d_from}-to-{d_to}.pdf")

# ═══════════════════════════════════════════════════════════════
# SEED
# ═══════════════════════════════════════════════════════════════
@app.route('/api/seed', methods=['POST'])
def seed():
    if query("SELECT COUNT(*) as c FROM items",one=True)['c']>0:
        return jsonify({'status':'already_seeded'})
    for s in [
        ('SUP001','Shree Gold Works','Ramesh Shah','9898001122','shree@gold.in','Gold 22K, Gold 18K','Ahmedabad',''),
        ('SUP002','Diamond Palace','Nilesh Patel','9876543210','info@diamondpalace.com','Diamonds, Platinum','Surat','Premium'),
        ('SUP003','Silver Craft Co.','Meera Joshi','9123456789','silver@craft.com','Silver','Jaipur',''),
    ]:
        mutate("INSERT OR IGNORE INTO suppliers(id,name,contact,phone,email,categories,city,notes) VALUES(?,?,?,?,?,?,?,?)",s)
    for it in [
        ('ITM001','Diamond Solitaire Ring','RNG-001','Ring','Gold 18K',4.2,'BIS 750',45000,68000,3,'SUP002','Diamond 0.5ct','GIA','Classic solitaire.','💍'),
        ('ITM002','Temple Necklace Set','NCK-002','Necklace','Gold 22K',28.5,'BIS 916',120000,175000,2,'SUP001','Ruby, Emerald','','South Indian temple jewellery.','📿'),
        ('ITM003','Diamond Bangle Set','BNG-003','Bangle','Gold 18K',18.0,'BIS 750',95000,145000,1,'SUP002','Diamond','IGI','Diamond-studded bangles.','💍'),
        ('ITM004','Silver Oxidised Earrings','EAR-004','Earring','Silver',8.5,'925',2500,4500,8,'SUP003','','','Oxidised silver jhumka.','👂'),
        ('ITM005','Gold Chain 22K','CHN-005','Chain','Gold 22K',10.0,'BIS 916',48000,62000,5,'SUP001','','','Machine-cut box chain.','🔗'),
        ('ITM006','Platinum Diamond Pendant','PND-006','Pendant','Platinum',3.1,'Pt950',32000,52000,2,'SUP002','Diamond 0.3ct','GIA','Heart pendant.','🔮'),
        ('ITM007','Rose Gold Bracelet','BRC-007','Bracelet','Rose Gold',6.8,'BIS 750',28000,42000,4,'SUP001','CZ','','Tennis bracelet.','⌚'),
        ('ITM008','Antique Meenakari Ring','RNG-008','Ring','Gold 22K',5.5,'BIS 916',22000,35000,0,'SUP001','Enamel','','Rajasthani meenakari ring.','💍'),
    ]:
        mutate("INSERT OR IGNORE INTO items(id,name,sku,category,material,weight,purity,cost,price,qty,supplier_id,stones,cert,description,emoji) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",it)
    for cu in [
        ('CUS001','Priya Sharma','9876512345','priya@email.com','Chennai','1990-05-15','2015-11-20','VIP',68000,5000),
        ('CUS002','Arjun Mehta','9812341234','arjun@email.com','Mumbai','1985-08-22','','',175000,12000),
        ('CUS003','Kavitha Rajan','9900112233','kavi@email.com','Coimbatore','1995-01-10','2020-02-14','Prefers traditional',42000,0),
    ]:
        mutate("INSERT OR IGNORE INTO customers(id,name,phone,email,address,birthday,anniversary,notes,total_spent,chit_balance) VALUES(?,?,?,?,?,?,?,?,?,?)",cu)
    mutate("INSERT OR IGNORE INTO gold_stock_log(id,entry_type,weight_kg,description) VALUES(?,?,?,?)",
           (uid(),'received',2.5,'Initial gold stock - 2.5 kg'))
    return jsonify({'status':'seeded'})

if __name__ == '__main__':
    init_db()
    app.run(debug=True, port=5000)
