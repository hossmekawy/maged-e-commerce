import sqlite3
import os
import time
from flask import Flask, render_template, request, redirect, url_for, g, session, flash
from werkzeug.utils import secure_filename
from datetime import datetime

# Handling Egypt Timezone cleanly
try:
    from zoneinfo import ZoneInfo
except ImportError:
    from datetime import timezone, timedelta
    ZoneInfo = lambda x: timezone(timedelta(hours=2)) # Default EET offset

app = Flask(__name__)
app.secret_key = 'maged_el_gamed_super_secret_cart_key'
DATABASE = 'maged_store.db'

# --- FILE UPLOAD CONFIGURATION ---
UPLOAD_FOLDER = os.path.join('static', 'uploads')
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 10 * 1024 * 1024 # 10 MB limit strictly enforced
# Extended allowed extensions for the logo
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp', 'svg', 'bmp', 'ico'}

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

# --- DATABASE SETUP & CONNECTIONS ---
def get_db():
    db = getattr(g, '_database', None)
    if db is None:
        db = g._database = sqlite3.connect(DATABASE)
        db.row_factory = sqlite3.Row 
    return db

@app.teardown_appcontext
def close_connection(exception):
    db = getattr(g, '_database', None)
    if db is not None:
        db.close()

def init_db():
    with app.app_context():
        db = get_db()
        cursor = db.cursor()
        
        # Site Settings Table (For Logo)
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        ''')
        
        # Products Table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                price REAL NOT NULL,
                stock INTEGER NOT NULL,
                created_at TEXT NOT NULL
            )
        ''')

        # Product Images Table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS product_images (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id INTEGER,
                image_path TEXT NOT NULL,
                FOREIGN KEY (product_id) REFERENCES products (id) ON DELETE CASCADE
            )
        ''')
        
        # Orders Table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_name TEXT NOT NULL,
                customer_phone TEXT NOT NULL,
                customer_address TEXT NOT NULL,
                total_price REAL NOT NULL,
                order_date TEXT NOT NULL
            )
        ''')

        # Order Items Table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS order_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER,
                product_id INTEGER,
                quantity INTEGER NOT NULL,
                price REAL NOT NULL,
                FOREIGN KEY (order_id) REFERENCES orders (id) ON DELETE CASCADE,
                FOREIGN KEY (product_id) REFERENCES products (id)
            )
        ''')
        db.commit()

def get_egypt_time():
    return datetime.now(ZoneInfo('Africa/Cairo')).strftime('%Y-%m-%d %I:%M %p')

# --- GLOBAL CONTEXT ---
@app.context_processor
def inject_global_settings():
    """Injects the site logo into all templates automatically."""
    logo = None
    try:
        db = get_db()
        cursor = db.cursor()
        cursor.execute("SELECT value FROM settings WHERE key = 'logo_path'")
        row = cursor.fetchone()
        if row:
            logo = row['value']
    except sqlite3.OperationalError:
        pass # Table might not exist yet before first run
    return dict(site_logo=logo)

# --- SETTINGS ROUTES ---
@app.route('/upload_logo', methods=['POST'])
def upload_logo():
    """Handles dynamic logo upload from the admin dashboard."""
    file = request.files.get('logo')
    if file and file.filename != '' and allowed_file(file.filename):
        filename = secure_filename(file.filename)
        unique_filename = f"logo_{int(time.time())}_{filename}" 
        file_path = os.path.join(app.config['UPLOAD_FOLDER'], unique_filename)
        file.save(file_path)
        
        db_path = f"uploads/{unique_filename}"
        db = get_db()
        cursor = db.cursor()
        
        # Insert or Update the logo path
        cursor.execute("SELECT * FROM settings WHERE key = 'logo_path'")
        if cursor.fetchone():
            cursor.execute("UPDATE settings SET value = ? WHERE key = 'logo_path'", (db_path,))
        else:
            cursor.execute("INSERT INTO settings (key, value) VALUES ('logo_path', ?)", (db_path,))
        db.commit()
        
    return redirect(url_for('dashboard'))

# --- EXISTING ROUTES ---
@app.route('/')
def store():
    db = get_db()
    cursor = db.cursor()
    search_query = request.args.get('q', '')
    
    if search_query:
        cursor.execute("SELECT * FROM products WHERE stock > 0 AND name LIKE ? ORDER BY id DESC", ('%' + search_query + '%',))
    else:
        cursor.execute("SELECT * FROM products WHERE stock > 0 ORDER BY id DESC")
        
    products = [dict(row) for row in cursor.fetchall()]

    for p in products:
        cursor.execute("SELECT image_path FROM product_images WHERE product_id = ?", (p['id'],))
        p['images'] = [row['image_path'] for row in cursor.fetchall()]

    return render_template('store.html', products=products)

@app.route('/admin')
def dashboard():
    db = get_db()
    cursor = db.cursor()

    cursor.execute("SELECT * FROM products ORDER BY id DESC")
    products = cursor.fetchall()

    cursor.execute('''
        SELECT o.id, o.customer_name, o.customer_phone, o.total_price, o.order_date,
               GROUP_CONCAT(p.name || ' (x' || oi.quantity || ')', ', ') as items
        FROM orders o
        JOIN order_items oi ON o.id = oi.order_id
        JOIN products p ON oi.product_id = p.id
        GROUP BY o.id
        ORDER BY o.id DESC
    ''')
    orders = cursor.fetchall()

    total_products = len(products)
    total_orders = len(orders)
    total_revenue = sum(order['total_price'] for order in orders) if orders else 0

    return render_template('index.html',
                           products=products, orders=orders,
                           total_products=total_products, total_orders=total_orders, total_revenue=total_revenue,
                           current_time=get_egypt_time())

@app.route('/add_product', methods=['POST'])
def add_product():
    name = request.form.get('name')
    price = float(request.form.get('price', 0))
    stock = int(request.form.get('stock', 0))
    created_at = get_egypt_time()
    images = request.files.getlist('images')

    if name and price > 0:
        db = get_db()
        cursor = db.cursor()
        
        cursor.execute("INSERT INTO products (name, price, stock, created_at) VALUES (?, ?, ?, ?)",
                       (name, price, stock, created_at))
        product_id = cursor.lastrowid

        saved_images_count = 0
        for file in images:
            if file and file.filename != '' and allowed_file(file.filename):
                if saved_images_count >= 5: break
                filename = secure_filename(file.filename)
                unique_filename = f"{int(time.time())}_{filename}" 
                file_path = os.path.join(app.config['UPLOAD_FOLDER'], unique_filename)
                file.save(file_path)
                
                cursor.execute("INSERT INTO product_images (product_id, image_path) VALUES (?, ?)", 
                               (product_id, f"uploads/{unique_filename}"))
                saved_images_count += 1
        db.commit()

    return redirect(url_for('dashboard'))

# ... cart and checkout routes remain exactly the same ...
@app.route('/add_to_cart/<int:product_id>', methods=['POST'])
def add_to_cart(product_id):
    quantity = int(request.form.get('quantity', 1))
    if 'cart' not in session: session['cart'] = {}
    pid_str = str(product_id)
    session['cart'][pid_str] = session['cart'].get(pid_str, 0) + quantity
    session.modified = True
    return redirect(url_for('view_cart'))

@app.route('/update_cart/<int:product_id>', methods=['POST'])
def update_cart(product_id):
    action = request.form.get('action')
    pid_str = str(product_id)
    if 'cart' in session and pid_str in session['cart']:
        if action == 'remove': session['cart'].pop(pid_str)
        elif action == 'update':
            new_qty = int(request.form.get('quantity', 1))
            if new_qty > 0: session['cart'][pid_str] = new_qty
            else: session['cart'].pop(pid_str)
        session.modified = True
    return redirect(url_for('view_cart'))

@app.route('/cart')
def view_cart():
    db = get_db()
    cursor = db.cursor()
    cart_items = []
    total_price = 0
    cart_session = session.get('cart', {})
    
    for pid, qty in list(cart_session.items()):
        cursor.execute("SELECT * FROM products WHERE id = ?", (pid,))
        product = cursor.fetchone()
        if product:
            actual_qty = min(qty, product['stock'])
            if actual_qty != qty:
                session['cart'][pid] = actual_qty
                session.modified = True
            item_total = product['price'] * actual_qty
            total_price += item_total
            cart_items.append({'product': product, 'quantity': actual_qty, 'item_total': item_total})
        else:
            session['cart'].pop(pid)
            session.modified = True

    return render_template('cart.html', cart_items=cart_items, total_price=total_price)

@app.route('/checkout', methods=['POST'])
def checkout():
    name = request.form.get('customer_name')
    phone = request.form.get('customer_phone')
    address = request.form.get('customer_address')
    order_date = get_egypt_time()
    cart_session = session.get('cart', {})

    if not cart_session or not name or not phone or not address:
        return redirect(url_for('view_cart'))

    db = get_db()
    cursor = db.cursor()
    total_order_price = 0

    for pid, qty in cart_session.items():
        cursor.execute("SELECT price, stock FROM products WHERE id = ?", (pid,))
        p = cursor.fetchone()
        if not p or p['stock'] < qty: return "Stock error."
        total_order_price += p['price'] * qty

    cursor.execute('''INSERT INTO orders (customer_name, customer_phone, customer_address, total_price, order_date) 
                      VALUES (?, ?, ?, ?, ?)''', (name, phone, address, total_order_price, order_date))
    order_id = cursor.lastrowid

    for pid, qty in cart_session.items():
        cursor.execute("SELECT price, stock FROM products WHERE id = ?", (pid,))
        p = cursor.fetchone()
        cursor.execute("INSERT INTO order_items (order_id, product_id, quantity, price) VALUES (?, ?, ?, ?)", 
                       (order_id, int(pid), qty, p['price']))
        cursor.execute("UPDATE products SET stock = ? WHERE id = ?", (p['stock'] - qty, int(pid)))

    db.commit()
    session.pop('cart', None)
    return redirect(url_for('order_success', order_id=order_id))

@app.route('/order_success/<int:order_id>')
def order_success(order_id):
    db = get_db()
    cursor = db.cursor()
    cursor.execute("SELECT * FROM orders WHERE id = ?", (order_id,))
    order = cursor.fetchone()
    if not order: return redirect(url_for('store'))
    cursor.execute('''SELECT p.name, oi.quantity, oi.price, (oi.quantity * oi.price) as item_total
                      FROM order_items oi JOIN products p ON oi.product_id = p.id WHERE oi.order_id = ?''', (order_id,))
    items = cursor.fetchall()
    return render_template('order_success.html', order=order, items=items)

@app.route('/product/<int:product_id>')
def product_detail(product_id):
    db = get_db()
    cursor = db.cursor()
    cursor.execute("SELECT * FROM products WHERE id = ?", (product_id,))
    product = cursor.fetchone()
    if not product: return redirect(url_for('store'))
    product_dict = dict(product)
    cursor.execute("SELECT image_path FROM product_images WHERE product_id = ?", (product_id,))
    product_dict['images'] = [row['image_path'] for row in cursor.fetchall()]
    return render_template('product_detail.html', product=product_dict)

@app.route('/delete_product/<int:product_id>', methods=['POST'])
def delete_product(product_id):
    db = get_db()
    cursor = db.cursor()
    cursor.execute("SELECT image_path FROM product_images WHERE product_id = ?", (product_id,))
    for img in cursor.fetchall():
        try: os.remove(os.path.join('static', img['image_path']))
        except OSError: pass
    cursor.execute("DELETE FROM product_images WHERE product_id = ?", (product_id,))
    cursor.execute("DELETE FROM products WHERE id = ?", (product_id,))
    db.commit()
    return redirect(url_for('dashboard'))

if __name__ == '__main__':
    init_db() 
    app.run(debug=True, port=5000)