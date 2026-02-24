# Micro Data Analyst

**Built with Flask · PostgreSQL · Chart.js · Bootstrap 5**

A personal data analytics dashboard where users can upload CSV/Excel files or enter data manually, explore interactive visualizations, and save datasets to their personalized dashboard.

---

## Features

- 🔐 User authentication (register, login, sessions)
- 📂 CSV and Excel file upload with automatic parsing
- ✏️ Manual CSV data entry with quick-load examples
- 📊 Interactive charts: Bar, Line, Pie, Doughnut, Radar, Polar Area (Chart.js)
- 🔄 Preview data before saving (data never stored without user consent)
- 💾 Save datasets with name + description to personal dashboard
- 📥 Download saved datasets as CSV or Excel
- 🗑️ Delete datasets from dashboard
- 🧹 Automatic data optimization and trimming on save

---

## Project Structure

```
micro-data-analyst/
├── app.py                  # Main Flask application
├── requirements.txt
├── templates/
│   ├── base.html           # Navbar, Bootstrap, flash messages
│   ├── index.html          # Landing page
│   ├── register.html
│   ├── login.html
│   ├── dashboard.html      # User's saved datasets
│   ├── upload.html         # File upload with drag & drop
│   ├── manual_entry.html   # Manual CSV entry
│   ├── visualize.html      # Preview + charts (pre-save)
│   └── view_dataset.html   # View saved dataset + charts
└── static/
    ├── css/
    ├── js/
    └── img/
```

---

## Setup

### 1. Clone and install dependencies

```bash
git clone <your-repo-url>
cd micro-data-analyst
pip install -r requirements.txt
```

### 2. Set up PostgreSQL

```sql
CREATE DATABASE micro_data_analyst;
CREATE USER postgres WITH PASSWORD 'password';
GRANT ALL PRIVILEGES ON DATABASE micro_data_analyst TO postgres;
```

Update the connection string in `app.py`:
```python
app.config['SQLALCHEMY_DATABASE_URI'] = 'postgresql://USER:PASSWORD@localhost/micro_data_analyst'
```

### 3. Initialize the database

```bash
python -c "from app import app, db; app.app_context().push(); db.create_all(); print('DB initialized')"
```

### 4. Run the app

```bash
python app.py
```

Visit: http://localhost:5000

---

## Key Design Decisions

### Pre-save preview flow
Data is stored temporarily in the Flask session after upload/entry. The user can explore charts freely before deciding to save. On save, the data is cleaned (`optimize_dataframe`) and persisted to PostgreSQL.

### Data optimization on save
- Empty rows/columns dropped
- Rows capped at 5,000 max
- Numeric columns auto-detected and cast
- Stored as JSON in the `data_json` column

### Chart.js integration
Charts are rendered client-side from data passed via `{{ chart_data | safe }}` in Jinja2. No AJAX needed for basic visualization. The API endpoint `/api/dataset/<id>/chartdata` is also available for future frontend use.

---

## Tech Stack

| Layer      | Technology                  |
|------------|-----------------------------|
| Backend    | Flask 3.x                   |
| ORM        | Flask-SQLAlchemy            |
| Auth       | Flask-Login + Werkzeug      |
| Database   | PostgreSQL (psycopg2)       |
| Data       | Pandas                      |
| Frontend   | Jinja2 + Bootstrap 5        |
| Charts     | Chart.js 4.x                |
| Icons      | Bootstrap Icons             |
| Fonts      | Space Grotesk, JetBrains Mono |

---

## Environment Variables (Production)

```bash
SECRET_KEY=<strong-random-key>
DATABASE_URL=postgresql://user:pass@host/dbname
```

Update `app.config['SECRET_KEY']` and `SQLALCHEMY_DATABASE_URI` accordingly, or use `python-dotenv`.
