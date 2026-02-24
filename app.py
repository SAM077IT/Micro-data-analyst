from flask import Flask, render_template, request, redirect, url_for, flash, session, jsonify, send_file, abort
from flask_session import Session
from redis import Redis
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
import pandas as pd
import json
import os
import io
import sys
from datetime import datetime
from functools import wraps

app = Flask(__name__)
app.config['SECRET_KEY'] = 'your-secret-key-change-in-production'
app.config['SQLALCHEMY_DATABASE_URI'] = 'postgresql://postgres:new_password@localhost:5432/micro_data_analyst'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['UPLOAD_FOLDER'] = 'uploads'
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16MB max

app.config['SESSION_TYPE'] = 'redis'
app.config['SESSION_REDIS'] = Redis.from_url('redis://127.0.0.1:6379')

Session(app)

ALLOWED_EXTENSIONS = {'csv', 'xlsx', 'xls', 'txt'}
PER_PAGE = 10  # Datasets per dashboard page

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = 'login'
login_manager.login_message_category = 'info'

os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)


# ─── Models ───────────────────────────────────────────────────────────────────

class User(UserMixin, db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    is_admin = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    datasets = db.relationship(
        'Dataset', backref='owner', lazy=True, cascade='all, delete-orphan')

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    @property
    def dataset_count(self):
        return len(self.datasets)

    @property
    def total_rows(self):
        return sum(d.row_count or 0 for d in self.datasets)


class Dataset(db.Model):
    __tablename__ = 'datasets'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text)
    source_type = db.Column(db.String(20))   # 'upload' or 'manual'
    row_count = db.Column(db.Integer)
    column_count = db.Column(db.Integer)
    columns_meta = db.Column(db.Text)         # JSON: column names + types
    # JSON: actual data (trimmed/optimized)
    data_json = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)

    def to_dict(self):
        return {
            'id': self.id, 'name': self.name, 'description': self.description,
            'source_type': self.source_type, 'row_count': self.row_count,
            'column_count': self.column_count,
            'created_at': self.created_at.strftime('%b %d, %Y'),
        }


# Create database
with app.app_context():
    db.create_all()


@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))


# ─── Decorators ───────────────────────────────────────────────────────────────

def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_admin:
            abort(403)
        return f(*args, **kwargs)
    return decorated


# ─── Helpers ──────────────────────────────────────────────────────────────────

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def parse_upload(file):
    filename = secure_filename(file.filename)
    ext = filename.rsplit('.', 1)[1].lower()
    df = pd.read_csv(
        file) if ext == 'csv' or ext == 'txt' else pd.read_excel(file)
    return df, filename


def optimize_dataframe(df, max_rows=5000):
    df = df.dropna(how='all').dropna(axis=1, how='all')
    if len(df) > max_rows:
        df = df.head(max_rows)
    for col in df.columns:
        try:
            df[col] = pd.to_numeric(df[col])
        except (ValueError, TypeError):
            pass
    return df


def df_to_chart_data(df):
    return {
        'labels':       df.columns.tolist(),
        'numeric_cols': df.select_dtypes(include='number').columns.tolist(),
        'string_cols':  df.select_dtypes(exclude='number').columns.tolist(),
        'rows':         df.head(200).values.tolist(),
        'columns':      df.columns.tolist(),
    }


def make_table_html(df):
    return df.head(50).to_html(
        classes='table table-hover table-sm align-middle', index=False, border=0
    )


# ─── Error Handlers ───────────────────────────────────────────────────────────

@app.errorhandler(403)
def forbidden(e):
    return render_template('403.html'), 403


@app.errorhandler(404)
def not_found(e):
    return render_template('404.html'), 404


# ─── Auth ─────────────────────────────────────────────────────────────────────

@app.route('/')
def index():
    return render_template('index.html')


@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        email = request.form.get('email', '').strip()
        password = request.form.get('password', '')
        confirm = request.form.get('confirm_password', '')
        if not all([username, email, password, confirm]):
            flash('All fields are required.', 'danger')
        elif password != confirm:
            flash('Passwords do not match.', 'danger')
        elif len(password) < 6:
            flash('Password must be at least 6 characters.', 'danger')
        elif User.query.filter_by(username=username).first():
            flash('Username already taken.', 'danger')
        elif User.query.filter_by(email=email).first():
            flash('Email already registered.', 'danger')
        else:
            user = User(username=username, email=email)
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            login_user(user)
            flash('Account created! Welcome to Micro Data Analyst.', 'success')
            return redirect(url_for('dashboard'))
    return render_template('register.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        identifier = request.form.get('identifier', '').strip()
        password = request.form.get('password', '')
        user = User.query.filter(
            (User.username == identifier) | (User.email == identifier)
        ).first()
        if user and user.check_password(password):
            login_user(user, remember=request.form.get('remember'))
            return redirect(request.args.get('next') or url_for('dashboard'))
        flash('Invalid credentials. Please try again.', 'danger')
    return render_template('login.html')


@app.route('/logout')
@login_required
def logout():
    logout_user()
    flash('You have been logged out.', 'info')
    return redirect(url_for('index'))


# ─── Dashboard (paginated) ────────────────────────────────────────────────────

@app.route('/dashboard')
@login_required
def dashboard():
    page = request.args.get('page', 1, type=int)
    pagination = Dataset.query\
        .filter_by(user_id=current_user.id)\
        .order_by(Dataset.created_at.desc())\
        .paginate(page=page, per_page=PER_PAGE, error_out=False)
    return render_template('dashboard.html', pagination=pagination, datasets=pagination.items)


# ─── Manual Entry ─────────────────────────────────────────────────────────────

@app.route('/data/manual', methods=['GET', 'POST'])
@login_required
def manual_entry():
    if request.method == 'POST':
        raw = request.form.get('csv_data', '')
        name = request.form.get('dataset_name', 'My Dataset').strip()
        try:
            df = pd.read_csv(io.StringIO(raw))
            df = optimize_dataframe(df)
            session['preview_data'] = df.to_json(orient='records')
            session['preview_name'] = name
            session['preview_source'] = 'manual'
            return redirect(url_for('visualize'))
        except Exception as e:
            flash(f'Could not parse data: {e}', 'danger')
    return render_template('manual_entry.html')


# ─── Upload ───────────────────────────────────────────────────────────────────

@app.route('/data/upload', methods=['GET', 'POST'])
@login_required
def upload():
    if request.method == 'POST':
        if 'file' not in request.files or request.files['file'].filename == '':
            flash('No file selected.', 'danger')
            return redirect(request.url)
        file = request.files['file']
        if not allowed_file(file.filename):
            flash('Only CSV, txt and Excel files are supported.', 'danger')
            return redirect(request.url)
        try:
            df, filename = parse_upload(file)
            df = optimize_dataframe(df)
            # print(df.to_json())
            name = request.form.get('dataset_name', '') or filename
            session['preview_data'] = df.to_json(orient='records')
            session['preview_name'] = name
            session['preview_source'] = 'upload'
            return redirect(url_for('visualize'))
        except Exception as e:
            flash(f'Error processing file: {e}', 'danger')
    return render_template('upload.html')


# ─── Visualize (preview — not saved yet) ─────────────────────────────────────

@app.route('/visualize')
@login_required
def visualize():
    preview_json = session.get('preview_data')
    if not preview_json:
        flash('No data to visualize. Upload or enter data first.', 'warning')
        return redirect(url_for('dashboard'))
    df = pd.read_json(io.StringIO(preview_json))
    return render_template(
        'visualize.html',
        chart_data=json.dumps(df_to_chart_data(df)),
        table_html=make_table_html(df),
        dataset_name=session.get('preview_name', 'Dataset'),
        source=session.get('preview_source', 'upload'),
        total_rows=len(df),
        total_cols=len(df.columns),
    )


# ─── Save Dataset ─────────────────────────────────────────────────────────────

@app.route('/data/save', methods=['POST'])
@login_required
def save_dataset():
    preview_json = session.get('preview_data')
    if not preview_json:
        flash('No data to save.', 'warning')
        return redirect(url_for('dashboard'))
    try:
        df = pd.read_json(io.StringIO(preview_json))
        name = request.form.get('dataset_name') or session.get(
            'preview_name', 'Dataset')
        description = request.form.get('description', '')
        source = session.get('preview_source', 'upload')
        ds = Dataset(
            name=name, description=description, source_type=source,
            row_count=len(df), column_count=len(df.columns),
            columns_meta=json.dumps(
                {col: str(df[col].dtype) for col in df.columns}),
            data_json=df.to_json(orient='records'),
            user_id=current_user.id,
        )
        db.session.add(ds)
        db.session.commit()
        session.pop('preview_data', None)
        session.pop('preview_name', None)
        session.pop('preview_source', None)
        flash(f'Dataset "{name}" saved successfully!', 'success')
        return redirect(url_for('view_dataset', dataset_id=ds.id))
    except Exception as e:
        flash(f'Error saving dataset: {e}', 'danger')
        return redirect(url_for('visualize'))


# ─── View Saved Dataset ───────────────────────────────────────────────────────

@app.route('/dataset/<int:dataset_id>')
@login_required
def view_dataset(dataset_id):
    ds = Dataset.query.filter_by(
        id=dataset_id, user_id=current_user.id).first_or_404()
    df = pd.read_json(io.StringIO(ds.data_json))
    return render_template(
        'view_dataset.html', ds=ds,
        chart_data=json.dumps(df_to_chart_data(df)),
        table_html=make_table_html(df),
        total_rows=len(df), total_cols=len(df.columns),
    )


# ─── Delete Dataset (own) ─────────────────────────────────────────────────────

@app.route('/dataset/<int:dataset_id>/delete', methods=['POST'])
@login_required
def delete_dataset(dataset_id):
    ds = Dataset.query.filter_by(
        id=dataset_id, user_id=current_user.id).first_or_404()
    db.session.delete(ds)
    db.session.commit()
    flash(f'Dataset "{ds.name}" deleted.', 'info')
    return redirect(url_for('dashboard'))


# ─── Download ─────────────────────────────────────────────────────────────────

@app.route('/dataset/<int:dataset_id>/download/<fmt>')
@login_required
def download_dataset(dataset_id, fmt):
    ds = Dataset.query.get_or_404(dataset_id) if current_user.is_admin \
        else Dataset.query.filter_by(id=dataset_id, user_id=current_user.id).first_or_404()
    df = pd.read_json(io.StringIO(ds.data_json))
    if fmt == 'csv':
        buf = io.StringIO()
        df.to_csv(buf, index=False)
        return send_file(io.BytesIO(buf.getvalue().encode()), mimetype='text/csv',
                         as_attachment=True, download_name=f'{ds.name}.csv')
    elif fmt == 'excel':
        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine='openpyxl') as writer:
            df.to_excel(writer, index=False)
        buf.seek(0)
        return send_file(buf, mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                         as_attachment=True, download_name=f'{ds.name}.xlsx')
    flash('Invalid format.', 'danger')
    return redirect(url_for('view_dataset', dataset_id=dataset_id))


# ─── API ──────────────────────────────────────────────────────────────────────

@app.route('/api/dataset/<int:dataset_id>/chartdata')
@login_required
def api_chart_data(dataset_id):
    ds = Dataset.query.get_or_404(dataset_id) if current_user.is_admin \
        else Dataset.query.filter_by(id=dataset_id, user_id=current_user.id).first_or_404()
    df = pd.read_json(io.StringIO(ds.data_json))
    return jsonify(df_to_chart_data(df))


# ─── ADMIN PANEL ──────────────────────────────────────────────────────────────

@app.route('/admin')
@login_required
@admin_required
def admin_panel():
    page = request.args.get('page', 1, type=int)
    search = request.args.get('q', '').strip()
    query = User.query
    if search:
        query = query.filter(
            (User.username.ilike(f'%{search}%')) | (
                User.email.ilike(f'%{search}%'))
        )
    pagination = query.order_by(User.created_at.desc()).paginate(
        page=page, per_page=15, error_out=False)

    total_users = User.query.count()
    total_datasets = Dataset.query.count()
    total_rows = db.session.query(db.func.sum(Dataset.row_count)).scalar() or 0
    upload_count = Dataset.query.filter_by(source_type='upload').count()
    manual_count = Dataset.query.filter_by(source_type='manual').count()

    return render_template('admin.html',
                           pagination=pagination, users=pagination.items, search=search,
                           total_users=total_users, total_datasets=total_datasets,
                           total_rows=total_rows, upload_count=upload_count, manual_count=manual_count,
                           )


@app.route('/admin/user/<int:user_id>')
@login_required
@admin_required
def admin_user_detail(user_id):
    user = User.query.get_or_404(user_id)
    page = request.args.get('page', 1, type=int)
    pagination = Dataset.query.filter_by(user_id=user_id)\
        .order_by(Dataset.created_at.desc())\
        .paginate(page=page, per_page=10, error_out=False)
    return render_template('admin_user.html', user=user, pagination=pagination, datasets=pagination.items)


@app.route('/admin/user/<int:user_id>/delete', methods=['POST'])
@login_required
@admin_required
def admin_delete_user(user_id):
    if user_id == current_user.id:
        flash('You cannot delete your own account.', 'danger')
        return redirect(url_for('admin_panel'))
    user = User.query.get_or_404(user_id)
    username = user.username
    db.session.delete(user)   # cascade deletes all their datasets
    db.session.commit()
    flash(f'User "{username}" and all their data deleted.', 'success')
    return redirect(url_for('admin_panel'))


@app.route('/admin/dataset/<int:dataset_id>/delete', methods=['POST'])
@login_required
@admin_required
def admin_delete_dataset(dataset_id):
    ds = Dataset.query.get_or_404(dataset_id)
    name = ds.name
    user_id = ds.user_id
    db.session.delete(ds)
    db.session.commit()
    flash(f'Dataset "{name}" deleted by admin.', 'success')
    ref = request.referrer or ''
    return redirect(url_for('admin_user_detail', user_id=user_id) if 'admin/user' in ref
                    else url_for('admin_panel'))


@app.route('/admin/user/<int:user_id>/toggle-admin', methods=['POST'])
@login_required
@admin_required
def admin_toggle_admin(user_id):
    if user_id == current_user.id:
        flash('You cannot change your own admin status.', 'danger')
        return redirect(url_for('admin_panel'))
    user = User.query.get_or_404(user_id)
    user.is_admin = not user.is_admin
    db.session.commit()
    flash(
        f'Admin access {"granted" if user.is_admin else "revoked"} for "{user.username}".', 'success')
    return redirect(url_for('admin_panel'))


# ─── CLI: Create superadmin ───────────────────────────────────────────────────

@app.cli.command('create-admin')
def create_admin():
    """Create a superadmin. Usage: flask create-admin"""
    import getpass
    username = input('Admin username: ').strip()
    email = input('Admin email: ').strip()
    password = getpass.getpass('Admin password: ')
    if User.query.filter_by(username=username).first():
        print('Username already exists.')
        sys.exit(1)
    user = User(username=username, email=email, is_admin=True)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    print(f'Superadmin "{username}" created.')


# ─── Template Filters ─────────────────────────────────────────────────────────

@app.template_filter('fromjson')
def fromjson_filter(s):
    return json.loads(s)


if __name__ == '__main__':
    with app.app_context():
        db.create_all()
    app.run(debug=True)
