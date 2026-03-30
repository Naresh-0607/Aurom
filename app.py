import sqlite3, os, json, io, uuid as _uuid
from flask import Flask, request, jsonify, send_file, render_template, g
from datetime import datetime, date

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

def rows2list(rows): return [dict(r) for r in rows]
def row2dict(row):   return dict(row) if row else None
def uid():           return _uuid.uuid4().hex[:10].upper()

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
        amount REAL DEFAULT 0, description TEXT,
        chit_type TEXT DEFAULT 'credit',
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
        item_description TEXT, advance REAL DEFAULT 0,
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
    CREATE TABLE IF NOT EXISTS restock_log (
        id TEXT PRIMARY KEY, item_id TEXT NOT NULL, item_name TEXT,
        qty_added INTEGER DEFAULT 0, qty_before INTEGER DEFAULT 0,
        qty_after INTEGER DEFAULT 0, cost_per_unit REAL DEFAULT 0,
        supplier_id TEXT, notes TEXT,
        restocked_at TEXT DEFAULT (datetime('now')),
        FOREIGN KEY(item_id) REFERENCES items(id)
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
    """)
    # safe migrations
    for col_sql in [
        "ALTER TABLE customers ADD COLUMN chit_balance REAL DEFAULT 0",
        "ALTER TABLE sales ADD COLUMN chit_amount REAL DEFAULT 0",
    ]:
        try: db.execute(col_sql)
        except: pass
    db.commit()
    db.close()

# ═══════════════════════════════════════════════════════════════
# PAGES
# ═══════════════════════════════════════════════════════════════
@app.route('/')
def index():       return render_template('index.html')

@app.route('/bills')
def bills_page():  return render_template('bills.html')

@app.route('/reports')
def reports_page():return render_template('reports.html')

# ═══════════════════════════════════════════════════════════════
# ITEMS
# ═══════════════════════════════════════════════════════════════
@app.route('/api/items', methods=['GET'])
def get_items():
    cat      = request.args.get('category','')
    mat      = request.args.get('material','')
    stock    = request.args.get('stock','')
    search   = request.args.get('q','')
    thresh   = int(get_setting('low_stock_threshold','3'))
    sql      = "SELECT i.*, s.name as supplier_name FROM items i LEFT JOIN suppliers s ON i.supplier_id=s.id WHERE 1=1"
    args     = []
    if cat:   sql += " AND i.category=?";                    args.append(cat)
    if mat:   sql += " AND i.material=?";                    args.append(mat)
    if stock == 'in':  sql += " AND i.qty>?";               args.append(thresh)
    elif stock=='low': sql += " AND i.qty>0 AND i.qty<=?";  args.append(thresh)
    elif stock=='out': sql += " AND i.qty=0"
    if search:
        sql += " AND (i.name LIKE ? OR i.sku LIKE ? OR i.category LIKE ?)"
        args += [f'%{search}%']*3
    sql += " ORDER BY i.created_at DESC"
    return jsonify(rows2list(query(sql, args)))

@app.route('/api/items', methods=['POST'])
def add_item():
    d   = request.json
    iid = uid()
    cat = d.get('category','ITM')
    sku = d.get('sku','').strip() or f"{cat[:3].upper()}-{iid[:4]}"
    mutate("""INSERT INTO items(id,name,sku,category,material,weight,purity,cost,price,qty,
              supplier_id,stones,cert,description,emoji,is_old_gold) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (iid,d['name'],sku,cat,d.get('material'),d.get('weight',0),d.get('purity',''),
         d.get('cost',0),d.get('price',0),d.get('qty',0),
         d.get('supplier_id') or None,d.get('stones',''),d.get('cert',''),
         d.get('description',''),d.get('emoji','💎'),d.get('is_old_gold',0)))
    return jsonify({'id':iid,'status':'created'})

@app.route('/api/items/<item_id>', methods=['PUT'])
def update_item(item_id):
    d = request.json
    mutate("""UPDATE items SET name=?,sku=?,category=?,material=?,weight=?,purity=?,
              cost=?,price=?,qty=?,supplier_id=?,stones=?,cert=?,description=?,emoji=? WHERE id=?""",
        (d['name'],d.get('sku'),d.get('category'),d.get('material'),d.get('weight',0),
         d.get('purity',''),d.get('cost',0),d.get('price',0),d.get('qty',0),
         d.get('supplier_id') or None,d.get('stones',''),d.get('cert',''),
         d.get('description',''),d.get('emoji','💎'),item_id))
    return jsonify({'status':'updated'})

@app.route('/api/items/<item_id>', methods=['DELETE'])
def delete_item(item_id):
    mutate("DELETE FROM items WHERE id=?",(item_id,))
    return jsonify({'status':'deleted'})

@app.route('/api/items/<item_id>/restock', methods=['POST'])
def restock_item(item_id):
    d       = request.json
    qty_add = int(d.get('qty_added',0))
    if qty_add <= 0: return jsonify({'error':'qty_added must be > 0'}),400
    item    = row2dict(query("SELECT * FROM items WHERE id=?",(item_id,),one=True))
    if not item: return jsonify({'error':'Not found'}),404
    q_bef   = item['qty']
    q_aft   = q_bef + qty_add
    mutate("UPDATE items SET qty=? WHERE id=?",(q_aft,item_id))
    mutate("""INSERT INTO restock_log(id,item_id,item_name,qty_added,qty_before,qty_after,
              cost_per_unit,supplier_id,notes) VALUES(?,?,?,?,?,?,?,?,?)""",
        (uid(),item_id,item['name'],qty_add,q_bef,q_aft,
         d.get('cost_per_unit',item['cost']),
         d.get('supplier_id') or item.get('supplier_id'),
         d.get('notes','')))
    return jsonify({'status':'restocked','qty_before':q_bef,'qty_after':q_aft})

@app.route('/api/restock-log', methods=['GET'])
def get_restock_log():
    return jsonify(rows2list(query(
        "SELECT r.*, s.name as supplier_name FROM restock_log r "
        "LEFT JOIN suppliers s ON r.supplier_id=s.id ORDER BY r.restocked_at DESC LIMIT 200")))

# ═══════════════════════════════════════════════════════════════
# CUSTOMERS
# ═══════════════════════════════════════════════════════════════
@app.route('/api/customers', methods=['GET'])
def get_customers():
    q = request.args.get('q','')
    if q:
        return jsonify(rows2list(query(
            "SELECT * FROM customers WHERE name LIKE ? OR phone LIKE ? ORDER BY name",
            (f'%{q}%',f'%{q}%'))))
    return jsonify(rows2list(query("SELECT * FROM customers ORDER BY name")))

@app.route('/api/customers', methods=['POST'])
def add_customer():
    d   = request.json
    cid = uid()
    mutate("""INSERT INTO customers(id,name,phone,email,address,birthday,anniversary,notes)
              VALUES(?,?,?,?,?,?,?,?)""",
        (cid,d['name'],d.get('phone',''),d.get('email',''),d.get('address',''),
         d.get('birthday',''),d.get('anniversary',''),d.get('notes','')))
    return jsonify({'id':cid,'status':'created'})

@app.route('/api/customers/<cid>', methods=['DELETE'])
def delete_customer(cid):
    mutate("DELETE FROM customers WHERE id=?",(cid,))
    return jsonify({'status':'deleted'})

@app.route('/api/customers/<cid>/chit', methods=['GET'])
def get_chit(cid):
    logs = rows2list(query(
        "SELECT * FROM chit_funds WHERE customer_id=? ORDER BY created_at DESC",(cid,)))
    cust = row2dict(query("SELECT chit_balance FROM customers WHERE id=?",(cid,),one=True))
    return jsonify({'balance':cust['chit_balance'] if cust else 0,'logs':logs})

@app.route('/api/customers/<cid>/chit', methods=['POST'])
def add_chit(cid):
    d      = request.json
    amount = float(d.get('amount',0))
    if amount <= 0: return jsonify({'error':'Amount must be > 0'}),400
    cust   = row2dict(query("SELECT * FROM customers WHERE id=?",(cid,),one=True))
    if not cust: return jsonify({'error':'Not found'}),404
    mutate("""INSERT INTO chit_funds(id,customer_id,customer_name,amount,description,chit_type)
              VALUES(?,?,?,?,?,?)""",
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
    d   = request.json
    sid = uid()
    mutate("""INSERT INTO suppliers(id,name,contact,phone,email,categories,city,notes)
              VALUES(?,?,?,?,?,?,?,?)""",
        (sid,d['name'],d.get('contact',''),d.get('phone',''),d.get('email',''),
         d.get('categories',''),d.get('city',''),d.get('notes','')))
    return jsonify({'id':sid,'status':'created'})

@app.route('/api/suppliers/<sid>', methods=['DELETE'])
def delete_supplier(sid):
    mutate("DELETE FROM suppliers WHERE id=?",(sid,))
    return jsonify({'status':'deleted'})

# ═══════════════════════════════════════════════════════════════
# SALES
# ═══════════════════════════════════════════════════════════════
@app.route('/api/sales', methods=['GET'])
def get_sales():
    date_filter = request.args.get('date','')
    limit       = int(request.args.get('limit',200))
    sql  = ("SELECT s.*,GROUP_CONCAT(si.item_name||' x'||si.qty,', ') as items_summary "
            "FROM sales s LEFT JOIN sale_items si ON si.sale_id=s.id WHERE 1=1")
    args = []
    if date_filter: sql += " AND date(s.sale_date)=?"; args.append(date_filter)
    sql += " GROUP BY s.id ORDER BY s.sale_date DESC LIMIT ?"; args.append(limit)
    return jsonify(rows2list(query(sql,args)))

@app.route('/api/sales/<sale_id>', methods=['GET'])
def get_sale(sale_id):
    sale = row2dict(query("SELECT * FROM sales WHERE id=?",(sale_id,),one=True))
    if not sale: return jsonify({'error':'Not found'}),404
    sale['items'] = rows2list(query("SELECT * FROM sale_items WHERE sale_id=?",(sale_id,)))
    return jsonify(sale)

@app.route('/api/sales', methods=['POST'])
def create_sale():
    d           = request.json
    sale_id     = uid()
    inv_no      = next_invoice()
    cart        = d.get('cart',[])
    discount    = float(d.get('discount',0))
    gst_rate    = float(get_setting('gst_rate','3'))
    og_weight   = float(d.get('old_gold_weight',0))
    og_rate     = float(d.get('old_gold_rate',0))
    og_value    = round(og_weight*og_rate,2)
    chit_amount = float(d.get('chit_amount',0))
    cust_id     = d.get('customer_id') or None

    subtotal = sum(c['price']*c['qty'] for c in cart)
    disc_amt = subtotal*discount/100
    taxable  = subtotal - disc_amt
    tax      = round(taxable*gst_rate/100,2)
    total    = max(0, round(taxable+tax-og_value-chit_amount))

    mutate("""INSERT INTO sales(id,invoice_no,customer_id,customer_name,discount,subtotal,
              tax,total,payment_method,old_gold_weight,old_gold_rate,old_gold_value,
              chit_amount,notes,status,sale_date) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,datetime('now'))""",
        (sale_id,inv_no,cust_id,d.get('customer_name','Walk-in'),discount,round(subtotal,2),
         tax,total,d.get('payment_method','Cash'),og_weight,og_rate,og_value,
         chit_amount,d.get('notes',''),'Completed'))

    for c in cart:
        ir = row2dict(query("SELECT * FROM items WHERE id=?",(c['item_id'],),one=True))
        mutate("""INSERT INTO sale_items(id,sale_id,item_id,item_name,category,material,
                  weight,qty,unit_price,total_price) VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (uid(),sale_id,c['item_id'],c['name'],
             ir['category'] if ir else '',ir['material'] if ir else '',
             ir['weight'] if ir else 0,c['qty'],c['price'],c['price']*c['qty']))
        mutate("UPDATE items SET qty=MAX(0,qty-?) WHERE id=?",(c['qty'],c['item_id']))

    if cust_id:
        mutate("UPDATE customers SET total_spent=total_spent+? WHERE id=?",(total,cust_id))
        if chit_amount>0:
            mutate("UPDATE customers SET chit_balance=MAX(0,chit_balance-?) WHERE id=?",
                   (chit_amount,cust_id))
            mutate("""INSERT INTO chit_funds(id,customer_id,customer_name,amount,description,chit_type,sale_id)
                      VALUES(?,?,?,?,?,?,?)""",
                (uid(),cust_id,d.get('customer_name',''),chit_amount,
                 f'Redeemed against {inv_no}','debit',sale_id))

    if og_weight>0:
        og_id = uid()
        mutate("""INSERT INTO old_gold_inventory(id,customer_id,customer_name,description,
                  weight,purity,rate_per_gram,value,sale_id) VALUES(?,?,?,?,?,?,?,?,?)""",
            (og_id,cust_id,d.get('customer_name','Walk-in'),
             d.get('old_gold_desc','Old Gold Received'),
             og_weight,d.get('old_gold_purity',''),og_rate,og_value,sale_id))
        mutate("""INSERT INTO items(id,name,sku,category,material,weight,purity,cost,price,
                  qty,description,emoji,is_old_gold) VALUES(?,?,?,'Old Gold','Old Gold',
                  ?,?,?,?,1,?,?,1)""",
            (uid(),f"Old Gold - {og_weight}g",f"OG-{og_id[:5]}",
             og_weight,d.get('old_gold_purity',''),og_value,round(og_value*1.1,2),
             f"Received from {d.get('customer_name','Customer')} against {inv_no}",'🥇'))

    return jsonify({'id':sale_id,'invoice_no':inv_no,'total':total,'status':'created'})

# ═══════════════════════════════════════════════════════════════
# ORDERS
# ═══════════════════════════════════════════════════════════════
@app.route('/api/orders', methods=['GET'])
def get_orders():
    status = request.args.get('status','')
    if status:
        return jsonify(rows2list(query(
            "SELECT * FROM orders WHERE status=? ORDER BY created_at DESC",(status,))))
    return jsonify(rows2list(query("SELECT * FROM orders ORDER BY created_at DESC")))

@app.route('/api/orders', methods=['POST'])
def add_order():
    d        = request.json
    oid      = uid()
    count    = query("SELECT COUNT(*) as c FROM orders",one=True)['c']
    order_no = f"ORD-{str(count+1).zfill(3)}"
    mutate("""INSERT INTO orders(id,order_no,customer_id,customer_name,item_description,
              advance,delivery_date,notes,status) VALUES(?,?,?,?,?,?,?,?,?)""",
        (oid,order_no,d.get('customer_id') or None,d.get('customer_name','Walk-in'),
         d['item_description'],d.get('advance',0),d.get('delivery_date',''),
         d.get('notes',''),'Pending'))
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
    return jsonify(rows2list(query(
        "SELECT * FROM old_gold_inventory ORDER BY received_at DESC")))

@app.route('/api/stats', methods=['GET'])
def get_stats():
    thresh        = int(get_setting('low_stock_threshold','3'))
    total_items   = query("SELECT COUNT(*) as c FROM items WHERE is_old_gold=0",one=True)['c']
    total_value   = query("SELECT COALESCE(SUM(price*qty),0) as v FROM items",one=True)['v']
    low_stock     = query("SELECT COUNT(*) as c FROM items WHERE qty>0 AND qty<=? AND is_old_gold=0",(thresh,),one=True)['c']
    out_stock     = query("SELECT COUNT(*) as c FROM items WHERE qty=0 AND is_old_gold=0",one=True)['c']
    month_rev     = query("SELECT COALESCE(SUM(total),0) as v FROM sales WHERE strftime('%Y-%m',sale_date)=strftime('%Y-%m','now')",one=True)['v']
    total_sales   = query("SELECT COUNT(*) as c FROM sales",one=True)['c']
    pending_orders= query("SELECT COUNT(*) as c FROM orders WHERE status='Pending'",one=True)['c']
    monthly       = rows2list(query(
        "SELECT strftime('%Y-%m',sale_date) as month,SUM(total) as revenue,COUNT(*) as count "
        "FROM sales GROUP BY month ORDER BY month DESC LIMIT 6"))
    cat_dist      = rows2list(query(
        "SELECT category,COUNT(*) as count FROM items WHERE is_old_gold=0 GROUP BY category"))
    low_items     = rows2list(query(
        "SELECT id,name,qty,category,emoji,sku FROM items WHERE qty<=? AND is_old_gold=0 ORDER BY qty",(thresh,)))
    recent        = rows2list(query(
        "SELECT s.invoice_no,s.customer_name,s.total,s.sale_date,s.status,"
        "GROUP_CONCAT(si.item_name,', ') as items "
        "FROM sales s LEFT JOIN sale_items si ON si.sale_id=s.id "
        "GROUP BY s.id ORDER BY s.sale_date DESC LIMIT 5"))
    return jsonify({'total_items':total_items,'total_value':total_value,'low_stock':low_stock,
        'out_stock':out_stock,'month_revenue':month_rev,'total_sales':total_sales,
        'pending_orders':pending_orders,'monthly_revenue':monthly,
        'category_distribution':cat_dist,'low_stock_items':low_items,'recent_sales':recent})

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
# PDF CORE HELPERS
# ═══════════════════════════════════════════════════════════════
def C():
    from reportlab.lib import colors
    return {
        'PRIMARY':   colors.HexColor('#2C3E50'),   # Dark blue-gray
        'SECONDARY': colors.HexColor('#7F8C8D'),   # Gray
        'ACCENT':    colors.HexColor('#3498DB'),   # Subtle blue
        'SUCCESS':   colors.HexColor('#27AE60'),   # Green
        'DANGER':    colors.HexColor('#E74C3C'),   # Red
        'LIGHT':     colors.HexColor('#ECF0F1'),   # Light gray
        'WHITE':     colors.white,
        'BG':        colors.HexColor('#F8F9FA'),   # Very light bg
    }

def P(text, size=9, color=None, bold=False, align='left'):
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib import colors as rc
    from reportlab.lib.enums import TA_LEFT, TA_CENTER, TA_RIGHT
    from reportlab.platypus import Paragraph as RP
    if color is None: color = rc.HexColor('#0D0C0A')
    fn = 'Helvetica-Bold' if bold else 'Helvetica'
    al = {'center':TA_CENTER,'right':TA_RIGHT,'left':TA_LEFT}.get(align,TA_LEFT)
    return RP(str(text), ParagraphStyle('_p',fontName=fn,fontSize=size,textColor=color,alignment=al))

def hdr_block(biz_name, sub_text):
    from reportlab.lib.units import mm
    from reportlab.platypus import Table, TableStyle
    c = C()
    # Clean single header bar
    h = Table([[P(biz_name, size=20, color=c['PRIMARY'], bold=True, align='center')]], colWidths=[174*mm])
    h.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,-1), c['BG']),
        ('TOPPADDING', (0,0), (-1,-1), 12),
        ('BOTTOMPADDING', (0,0), (-1,-1), 12),
        ('LINEBELOW', (0,0), (-1,-1), 1.5, c['PRIMARY']),
    ]))
    return [h]

def plain_table(header_labels, rows_data, col_widths):
    from reportlab.platypus import Table, TableStyle
    c  = C()
    th = [P(h, size=8, color=c['WHITE'], bold=True) for h in header_labels]
    t  = Table([th]+rows_data, colWidths=col_widths)
    t.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), c['PRIMARY']),
        ('ROWBACKGROUNDS', (0,1), (-1,-1), [c['WHITE'], c['BG']]),
        ('TOPPADDING', (0,0), (-1,-1), 6),
        ('BOTTOMPADDING', (0,0), (-1,-1), 6),
        ('LEFTPADDING', (0,0), (-1,-1), 8),
        ('RIGHTPADDING', (0,0), (-1,-1), 8),
        ('LINEBELOW', (0,0), (-1,-1), 0.25, c['SECONDARY']),
        ('GRID', (0,0), (-1,-1), 0.15, c['LIGHT']),
    ]))
    return t

# ═══════════════════════════════════════════════════════════════
# INVOICE PDF
# ═══════════════════════════════════════════════════════════════
@app.route('/api/sales/<sale_id>/bill', methods=['GET'])
def generate_bill(sale_id):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import (SimpleDocTemplate, Table, TableStyle,
                                     Spacer, HRFlowable)

    sale = row2dict(query("SELECT * FROM sales WHERE id=?",(sale_id,),one=True))
    if not sale: return jsonify({'error':'Not found'}),404
    items = rows2list(query("SELECT * FROM sale_items WHERE sale_id=?",(sale_id,)))
    biz   = {r['key']:r['value'] for r in query("SELECT key,value FROM settings")}
    c     = C()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf,pagesize=A4,topMargin=16*mm,bottomMargin=16*mm,
                             leftMargin=20*mm,rightMargin=20*mm)
    story = hdr_block(biz.get('business_name','Aurum Jewellers'),'TAX INVOICE')
    story.append(Spacer(1,5*mm))

    sale_date = (sale.get('sale_date') or str(date.today()))[:10]
    info = Table([
        [P('BILL TO',size=8,color=c['SECONDARY'],bold=True),'',
         P('INVOICE DETAILS',size=8,color=c['SECONDARY'],bold=True),''],
        [P(sale.get('customer_name','Walk-in'),size=12,bold=True,color=c['PRIMARY']),'',
         P('Invoice No.',size=8,color=c['SECONDARY']),
         P(sale.get('invoice_no',''),size=10,bold=True,align='right')],
        ['','',P('Date',size=8,color=c['SECONDARY']),P(sale_date,size=9,align='right')],
        ['','',P('Payment',size=8,color=c['SECONDARY']),
         P(sale.get('payment_method','Cash'),size=9,align='right')],
    ],colWidths=[88*mm,16*mm,42*mm,28*mm])
    from reportlab.platypus import TableStyle as TS
    info.setStyle(TS([
        ('VALIGN',(0,0),(-1,-1),'TOP'),
        ('TOPPADDING',(0,0),(-1,-1),4),('BOTTOMPADDING',(0,0),(-1,-1),4),
        ('LINEBELOW',(2,3),(3,3),0.5,c['ACCENT']),
    ]))
    story += [info, Spacer(1,6*mm)]

    # Items table - clean minimal design
    col_w = [8*mm,70*mm,24*mm,16*mm,22*mm,28*mm,6*mm]
    irows = [[P(h,size=8,color=c['WHITE'],bold=True,align=al)
               for h,al in [('#','left'),('ITEM','left'),('MATERIAL','left'),
                             ('WEIGHT','right'),('QTY','right'),('AMOUNT','right'),('','left')]]]
    for i,it in enumerate(items):
        irows.append([P(str(i+1)),P(f"{it['item_name']}"),P(it.get('material','')),
                       P(f"{it.get('weight',0)}g",align='right'),
                       P(str(it.get('qty',1)),align='right'),
                       P(f"Rs.{it['total_price']:,.0f}",align='right'),P('')])
    from reportlab.platypus import Table as TBL, TableStyle as TS2
    itbl = TBL(irows,colWidths=col_w)
    itbl.setStyle(TS2([
        ('BACKGROUND',(0,0),(-1,0),c['PRIMARY']),
        ('ROWBACKGROUNDS',(0,1),(-1,-1),[c['WHITE'],c['BG']]),
        ('TOPPADDING',(0,0),(-1,-1),7),('BOTTOMPADDING',(0,0),(-1,-1),7),
        ('LEFTPADDING',(0,0),(-1,-1),8),('RIGHTPADDING',(0,0),(-1,-1),8),
        ('LINEBELOW',(0,0),(-1,-1),0.25,c['LIGHT']),
        ('VALIGN',(0,0),(-1,-1),'MIDDLE'),
    ]))
    story += [itbl, Spacer(1,5*mm)]

    # Totals - clean design
    disc_amt = float(sale['subtotal'])*float(sale['discount'])/100
    trows = []
    trows.append(['',P('Subtotal',size=9),P(f"Rs.{float(sale['subtotal']):,.0f}",size=9,align='right')])
    if float(sale['discount'])>0:
        trows.append(['',P(f"Discount ({float(sale['discount']):.0f}%)",size=9),
                       P(f"- Rs.{disc_amt:,.0f}",size=9,color=c['DANGER'],align='right')])
    if float(sale.get('old_gold_value',0) or 0)>0:
        trows.append(['',
            P(f"Old Gold ({sale.get('old_gold_weight',0)}g @ Rs.{float(sale.get('old_gold_rate',0) or 0):,.0f}/g)",
              size=9,color=c['DANGER']),
            P(f"- Rs.{float(sale.get('old_gold_value',0) or 0):,.0f}",size=9,color=c['DANGER'],align='right')])
    if float(sale.get('chit_amount',0) or 0)>0:
        trows.append(['',
            P('Chit Fund Redemption',size=9,color=c['SUCCESS']),
            P(f"- Rs.{float(sale.get('chit_amount',0) or 0):,.0f}",size=9,color=c['SUCCESS'],align='right')])
    trows.append(['',P(f"GST ({get_setting('gst_rate','3')}%)",size=9),
                   P(f"Rs.{float(sale['tax']):,.0f}",size=9,align='right')])
    trows.append(['',
        P('TOTAL AMOUNT',size=12,bold=True,color=c['PRIMARY']),
        P(f"Rs.{float(sale['total']):,.0f}",size=12,bold=True,color=c['PRIMARY'],align='right')])

    ttbl = TBL(trows,colWidths=[100*mm,46*mm,28*mm])
    ttbl.setStyle(TS2([
        ('TOPPADDING',(0,0),(-1,-1),5),('BOTTOMPADDING',(0,0),(-1,-1),5),
        ('LINEABOVE',(1,-1),(2,-1),2,c['PRIMARY']),
        ('BACKGROUND',(1,-1),(2,-1),c['BG']),
    ]))
    story += [ttbl, Spacer(1,8*mm)]
    story.append(HRFlowable(width='100%',thickness=0.5,color=c['LIGHT']))
    story.append(Spacer(1,4*mm))
    for line in [biz.get('address',''),
                 f"Ph: {biz.get('phone','')}  |  {biz.get('email','')}",
                 f"GST No: {biz.get('gst_number','')}",
                 'Thank you for shopping with us!']:
        story.append(P(line,size=8,color=c['SECONDARY'],align='center'))
    story.append(Spacer(1,3*mm))
    story.append(P(f"- {biz.get('business_name','Aurum Jewellers')} -",
                    size=9,color=c['PRIMARY'],bold=True,align='center'))

    doc.build(story)
    buf.seek(0)
    return send_file(buf,mimetype='application/pdf',as_attachment=True,
                     download_name=f"Invoice-{sale.get('invoice_no','bill')}.pdf")

# ═══════════════════════════════════════════════════════════════
# DAILY REPORT PDF
# ═══════════════════════════════════════════════════════════════
@app.route('/api/reports/daily', methods=['GET'])
def daily_report():
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import (SimpleDocTemplate, Table, TableStyle,
                                     Spacer, HRFlowable)

    report_date   = request.args.get('date', str(date.today()))
    biz           = {r['key']:r['value'] for r in query("SELECT key,value FROM settings")}
    c             = C()
    thresh        = int(biz.get('low_stock_threshold','3'))

    day_sales     = rows2list(query(
        "SELECT s.*,GROUP_CONCAT(si.item_name||' x'||si.qty,', ') as items_list "
        "FROM sales s LEFT JOIN sale_items si ON si.sale_id=s.id "
        "WHERE date(s.sale_date)=? GROUP BY s.id ORDER BY s.sale_date",(report_date,)))
    day_sis       = rows2list(query(
        "SELECT si.qty FROM sale_items si JOIN sales s ON s.id=si.sale_id "
        "WHERE date(s.sale_date)=?",(report_date,)))
    og_rx         = rows2list(query(
        "SELECT * FROM old_gold_inventory WHERE date(received_at)=?",(report_date,)))
    restock_today = rows2list(query(
        "SELECT r.*,s.name as supplier_name FROM restock_log r "
        "LEFT JOIN suppliers s ON r.supplier_id=s.id "
        "WHERE date(r.restocked_at)=? ORDER BY r.restocked_at",(report_date,)))
    low_items     = rows2list(query(
        "SELECT name,sku,qty,category FROM items WHERE qty<=? AND is_old_gold=0 ORDER BY qty",(thresh,)))
    chit_today    = rows2list(query(
        "SELECT cf.*,cu.name as cname FROM chit_funds cf "
        "LEFT JOIN customers cu ON cu.id=cf.customer_id "
        "WHERE date(cf.created_at)=? ORDER BY cf.created_at",(report_date,)))

    total_rev    = sum(s['total'] for s in day_sales)
    total_tax    = sum(s['tax']   for s in day_sales)
    total_og     = sum(float(s.get('old_gold_value',0) or 0) for s in day_sales)
    total_chit   = sum(float(s.get('chit_amount',0) or 0)    for s in day_sales)
    items_sold   = sum(r['qty']  for r in day_sis)
    restock_qty  = sum(r['qty_added'] for r in restock_today)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf,pagesize=A4,topMargin=16*mm,bottomMargin=16*mm,
                             leftMargin=20*mm,rightMargin=20*mm)
    story = hdr_block(biz.get('business_name','Aurum Jewellers'),'DAILY SALES REPORT')
    story.append(Spacer(1,4*mm))
    story.append(P(f"Date: {report_date}   Generated: {datetime.now().strftime('%d %b %Y %H:%M')}",
                   size=8,color=c['SECONDARY'],align='center'))
    story.append(Spacer(1,5*mm))

    # KPI grid - clean design
    from reportlab.platypus import Table as TBL, TableStyle as TS
    labels = ['REVENUE','TRANSACTIONS','ITEMS SOLD','GST','OLD GOLD','CHIT USED','RESTOCKED']
    vals   = [f"Rs.{total_rev:,.0f}", str(len(day_sales)), str(items_sold),
              f"Rs.{total_tax:,.0f}", f"Rs.{total_og:,.0f}",
              f"Rs.{total_chit:,.0f}", f"{restock_qty} pcs"]
    w7 = [174/7*mm]*7
    kpi = TBL([
        [P(l,size=7,color=c['WHITE'],bold=True,align='center') for l in labels],
        [P(v,size=11,bold=True,align='center')                for v in vals],
    ],colWidths=w7)
    kpi.setStyle(TS([
        ('BACKGROUND',(0,0),(-1,0),c['PRIMARY']),
        ('BACKGROUND',(0,1),(-1,1),c['BG']),
        ('TOPPADDING',(0,0),(-1,-1),8),('BOTTOMPADDING',(0,0),(-1,-1),8),
        ('LINEAFTER',(0,0),(5,-1),0.25,c['LIGHT']),
        ('BOX',(0,0),(-1,-1),0.5,c['SECONDARY']),
    ]))
    story += [kpi, Spacer(1,8*mm)]

    def sec(title, col=None):
        story.append(P(title,size=12,bold=True,color=col or c['PRIMARY']))
        story.append(Spacer(1,3*mm))

    # Sales transactions
    sec('SALES TRANSACTIONS')
    if day_sales:
        hdrs = ['Invoice','Customer','Items','Disc','Chit','Old Gold','Total','Pay']
        cw   = [20*mm,28*mm,38*mm,10*mm,18*mm,18*mm,22*mm,18*mm]
        rows = []
        for s in day_sales:
            rows.append([
                P(s['invoice_no'] or '',size=8),
                P(s['customer_name'] or 'Walk-in',size=8),
                P((s['items_list'] or '')[:40],size=7),
                P(f"{float(s['discount']):.0f}%",size=8,align='right'),
                P(f"Rs.{float(s.get('chit_amount',0) or 0):,.0f}",size=8,align='right'),
                P(f"Rs.{float(s.get('old_gold_value',0) or 0):,.0f}",size=8,align='right'),
                P(f"Rs.{float(s['total']):,.0f}",size=8,bold=True,align='right'),
                P(s['payment_method'] or '',size=7),
            ])
        rows.append([P(''),P(''),P(''),P(''),P(''),
                     P('TOTAL',size=9,bold=True,color=c['PRIMARY'],align='right'),
                     P(f"Rs.{total_rev:,.0f}",size=9,bold=True,color=c['PRIMARY'],align='right'),P('')])
        t = TBL([[P(h,size=8,color=c['WHITE'],bold=True) for h in hdrs]]+rows,colWidths=cw)
        t.setStyle(TS([
            ('BACKGROUND',(0,0),(-1,0),c['PRIMARY']),
            ('ROWBACKGROUNDS',(0,1),(-1,-2),[c['WHITE'],c['BG']]),
            ('BACKGROUND',(0,-1),(-1,-1),c['BG']),
            ('TOPPADDING',(0,0),(-1,-1),6),('BOTTOMPADDING',(0,0),(-1,-1),6),
            ('LEFTPADDING',(0,0),(-1,-1),6),('RIGHTPADDING',(0,0),(-1,-1),6),
            ('LINEBELOW',(0,-1),(-1,-1),1.5,c['PRIMARY']),
            ('BOX',(0,0),(-1,-1),0.25,c['LIGHT']),
        ]))
        story += [t, Spacer(1,8*mm)]
    else:
        story.append(P('No sales recorded for this date.',size=9,color=c['SECONDARY']))
        story.append(Spacer(1,8*mm))

    # Restock
    if restock_today:
        sec('RESTOCK ACTIVITY')
        story.append(plain_table(
            ['Item','Supplier','Before','+Added','After','Cost/Unit','Notes'],
            [[P(r['item_name'],size=8),P(r.get('supplier_name','') or '',size=8),
              P(str(r['qty_before']),size=8,align='right'),
              P(f"+{r['qty_added']}",size=8,bold=True,align='right',color=c['GREEN']),
              P(str(r['qty_after']),size=8,align='right'),
              P(f"Rs.{float(r.get('cost_per_unit',0) or 0):,.0f}",size=8,align='right'),
              P(r.get('notes','') or '',size=7)] for r in restock_today],
            [50*mm,34*mm,16*mm,16*mm,16*mm,22*mm,20*mm]))
        story.append(Spacer(1,8*mm))

    # Old Gold
    if og_rx:
        sec('OLD GOLD RECEIVED')
        story.append(plain_table(
            ['Customer','Description','Weight','Purity','Rate/g','Value'],
            [[P(og['customer_name'],size=8),P(og['description'],size=8),
              P(f"{og['weight']}g",size=8,align='right'),P(og.get('purity','') or '',size=8),
              P(f"Rs.{float(og['rate_per_gram'] or 0):,.0f}",size=8,align='right'),
              P(f"Rs.{float(og['value'] or 0):,.0f}",size=8,bold=True,align='right')] for og in og_rx],
            [38*mm,46*mm,18*mm,18*mm,26*mm,28*mm]))
        story.append(Spacer(1,8*mm))

    # Chit
    if chit_today:
        sec('CHIT FUND ACTIVITY')
        story.append(plain_table(
            ['Customer','Description','Type','Amount'],
            [[P(cf.get('cname','') or '',size=8),P(cf.get('description','') or '',size=8),
              P('Credit' if cf['chit_type']=='credit' else 'Debit',size=8,bold=True,
                color=c['GREEN'] if cf['chit_type']=='credit' else c['RED']),
              P(f"Rs.{float(cf['amount'] or 0):,.0f}",size=8,bold=True,align='right')] for cf in chit_today],
            [60*mm,66*mm,24*mm,24*mm]))
        story.append(Spacer(1,8*mm))

    # Low stock
    if low_items:
        sec('LOW STOCK ALERTS', col=c['RED'])
        story.append(plain_table(
            ['SKU','Item Name','Category','Remaining'],
            [[P(it['sku'],size=8),P(it['name'],size=8),P(it['category'],size=8),
              P('OUT' if it['qty']==0 else str(it['qty']),size=8,bold=True,
                color=c['DANGER'] if it['qty']==0 else c['PRIMARY'])] for it in low_items],
            [25*mm,85*mm,34*mm,30*mm]))
        story.append(Spacer(1,8*mm))

    story.append(HRFlowable(width='100%',thickness=0.5,color=c['LIGHT']))
    story.append(Spacer(1,4*mm))
    story.append(P(f"{biz.get('business_name','')}  |  {biz.get('address','')}  |  GST: {biz.get('gst_number','')}",
                   size=7,color=c['SECONDARY'],align='center'))
    story.append(P(f"Generated {datetime.now().strftime('%d %b %Y %H:%M')} - Aurum IMS",
                   size=7,color=c['SECONDARY'],align='center'))
    doc.build(story)
    buf.seek(0)
    return send_file(buf,mimetype='application/pdf',as_attachment=True,
                     download_name=f"Aurum-Report-{report_date}.pdf")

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
        mutate("""INSERT OR IGNORE INTO items(id,name,sku,category,material,weight,purity,
                  cost,price,qty,supplier_id,stones,cert,description,emoji) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",it)
    for cu in [
        ('CUS001','Priya Sharma','9876512345','priya@email.com','Chennai','1990-05-15','2015-11-20','VIP',68000,5000),
        ('CUS002','Arjun Mehta','9812341234','arjun@email.com','Mumbai','1985-08-22','','',175000,12000),
        ('CUS003','Kavitha Rajan','9900112233','kavi@email.com','Coimbatore','1995-01-10','2020-02-14','Prefers traditional',42000,0),
    ]:
        mutate("""INSERT OR IGNORE INTO customers(id,name,phone,email,address,birthday,
                  anniversary,notes,total_spent,chit_balance) VALUES(?,?,?,?,?,?,?,?,?,?)""",cu)
    return jsonify({'status':'seeded'})

if __name__ == '__main__':
    init_db()
    app.run(debug=True, port=5000)
