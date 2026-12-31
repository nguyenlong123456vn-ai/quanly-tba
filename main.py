import os, io, hashlib, csv, zipfile
from datetime import datetime, date, timedelta
from functools import wraps
from flask import Flask, request, redirect, url_for, session, flash, render_template_string, send_file
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from openpyxl import load_workbook

app=Flask(__name__)
app.secret_key=os.environ.get('SECRET_KEY','change-this-secret-before-production')
url=os.environ.get('DATABASE_URL')
if not url and (os.environ.get('RENDER') == 'true' or os.environ.get('RENDER_SERVICE_ID')):
 raise RuntimeError('DATABASE_URL is required on Render. Configure an external PostgreSQL database; local SQLite is not persistent on Render Free.')
if not url: url='sqlite:///pmt_tba_local.db'
if url.startswith('postgres://'): url=url.replace('postgres://','postgresql://',1)
app.config.update(SQLALCHEMY_DATABASE_URI=url,SQLALCHEMY_TRACK_MODIFICATIONS=False,SQLALCHEMY_ENGINE_OPTIONS={'pool_pre_ping':True})
db=SQLAlchemy(app)

class User(db.Model):
 id=db.Column(db.Integer,primary_key=True); username=db.Column(db.String(80),unique=True,nullable=False); password_hash=db.Column(db.String(255),nullable=False); role=db.Column(db.String(20),default='viewer'); active=db.Column(db.Boolean,default=True)
class Transformer(db.Model):
 code=db.Column(db.String(100),primary_key=True); name=db.Column(db.String(255),default=''); rated_kva=db.Column(db.Float); feeder=db.Column(db.String(120),default='')
class Reading(db.Model):
 id=db.Column(db.Integer,primary_key=True); code=db.Column(db.String(100),index=True,nullable=False); name=db.Column(db.String(255),default=''); ts=db.Column(db.DateTime,index=True,nullable=False); ua=db.Column(db.Float); ub=db.Column(db.Float); uc=db.Column(db.Float); ia=db.Column(db.Float); ib=db.Column(db.Float); ic=db.Column(db.Float); pt=db.Column(db.Float); qt=db.Column(db.Float); source=db.Column(db.String(255)); fingerprint=db.Column(db.String(64),unique=True)
class ImportLog(db.Model):
 id=db.Column(db.Integer,primary_key=True); filename=db.Column(db.String(255)); sha=db.Column(db.String(64),unique=True); imported_at=db.Column(db.DateTime,default=datetime.utcnow); added=db.Column(db.Integer,default=0); skipped=db.Column(db.Integer,default=0); message=db.Column(db.String(255),default='')
class Incident(db.Model):
 id=db.Column(db.Integer,primary_key=True); code=db.Column(db.String(100),index=True); kind=db.Column(db.String(40)); month=db.Column(db.String(7)); status=db.Column(db.String(30),default='Chưa xử lý'); owner=db.Column(db.String(120),default=''); action=db.Column(db.Text,default=''); result=db.Column(db.Text,default=''); updated_at=db.Column(db.DateTime,default=datetime.utcnow,onupdate=datetime.utcnow); __table_args__=(db.UniqueConstraint('code','kind','month'),)
class Setting(db.Model):
 key=db.Column(db.String(40),primary_key=True); value=db.Column(db.String(80))
DEFAULTS={'u_high':'240','u_low':'198','imbalance':'30','overload':'100','continuous_minutes':'120','max_gap_minutes':'45','nominal_voltage':'220'}
def cfg(k):
 x=Setting.query.get(k); return float(x.value) if x else float(DEFAULTS[k])
def init_db():
 db.create_all()
 for k,v in DEFAULTS.items():
  if not Setting.query.get(k): db.session.add(Setting(key=k,value=v))
 admin=os.environ.get('ADMIN_USERNAME','admin'); pw=os.environ.get('ADMIN_PASSWORD')
 if pw and not User.query.filter_by(username=admin).first(): db.session.add(User(username=admin,password_hash=generate_password_hash(pw),role='admin'))
 db.session.commit()

def login_required(fn):
 @wraps(fn)
 def w(*a,**kw):
  if not session.get('uid'): return redirect(url_for('login',next=request.path))
  return fn(*a,**kw)
 return w
def admin_required(fn):
 @wraps(fn)
 @login_required
 def w(*a,**kw):
  u=User.query.get(session['uid'])
  if not u or u.role!='admin': return 'Không đủ quyền truy cập',403
  return fn(*a,**kw)
 return w
def current_user(): return User.query.get(session.get('uid'))
def n(v):
 try: return float(str(v).replace(',','.')) if v not in (None,'') else None
 except: return None
def dt(v):
 if isinstance(v,datetime): return v
 if isinstance(v,date): return datetime.combine(v,datetime.min.time())
 s=str(v or '').strip()
 for f in ('%d/%m/%Y %H:%M:%S','%d/%m/%Y %H:%M','%Y-%m-%d %H:%M:%S','%Y-%m-%d %H:%M'):
  try:return datetime.strptime(s,f)
  except:pass
 return None
def load_pct(r):
 t=Transformer.query.get(r.code); kva=t.rated_kva if t else None
 if not kva or kva<=0 or (r.pt is None and r.qt is None): return None
 return ((r.pt or 0)**2+(r.qt or 0)**2)**.5/kva*100
def imbalance(r):
 vals=[r.ia,r.ib,r.ic]
 if any(x is None for x in vals): return None
 avg=sum(vals)/3
 return max(abs(x-avg) for x in vals)/avg*100 if avg>0 else None
def alerts(r):
 a=[]
 if any(v is not None and v>=cfg('u_high') for v in [r.ua,r.ub,r.uc]):a.append('Điện áp cao')
 if any(v is not None and 0<v<cfg('u_low') for v in [r.ua,r.ub,r.uc]):a.append('Điện áp thấp')
 im=imbalance(r)
 if im is not None and im>=cfg('imbalance'):a.append('Lệch pha')
 lp=load_pct(r)
 if lp is not None and lp>=cfg('overload'):a.append('Quá tải')
 return a

def month_bounds(key):
 y,m=map(int,key.split('-')); start=datetime(y,m,1); end=datetime(y+1,1,1) if m==12 else datetime(y,m+1,1); prev=(date(y-1,12,1) if m==1 else date(y,m-1,1)).strftime('%Y-%m'); return start,end,prev
def month_events(key):
 start,end,_=month_bounds(key); rows=Reading.query.filter(Reading.ts>=start,Reading.ts<end).order_by(Reading.code,Reading.ts).all(); d={}
 for r in rows:
  for k in alerts(r):
   x=d.setdefault((r.code,k),{'code':r.code,'name':r.name,'kind':k,'days':set()}); x['days'].add(r.ts.date())
 return [{**x,'days':len(x['days'])} for x in d.values()]
def continuous_top(key,limit=20):
 start,end,_=month_bounds(key); rows=Reading.query.filter(Reading.ts>=start,Reading.ts<end).order_by(Reading.code,Reading.ts).all(); groups={}
 for r in rows:
  p=load_pct(r)
  if p is not None: groups.setdefault(r.code,[]).append((r.ts,p,r.name))
 out=[]; need=cfg('continuous_minutes'); gap=cfg('max_gap_minutes')
 for code,ss in groups.items():
  run=[]; peak=0; best=0; name=ss[-1][2]
  def finish(run,best):
   if len(run)>=2 and (run[-1][0]-run[0][0]).total_seconds()/60>=need: return max(best,max(x[1] for x in run))
   return best
  for item in ss:
   if item[1]<cfg('overload'): best=finish(run,best);run=[];continue
   if run and (item[0]-run[-1][0]).total_seconds()/60>gap: best=finish(run,best);run=[]
   run.append(item)
  best=finish(run,best)
  if best: out.append({'code':code,'name':name,'load':best})
 return sorted(out,key=lambda x:-x['load'])[:limit]

BASE='''<!doctype html><html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Quản lý TBA PMT</title><style>body{font:14px Arial;background:#f3f6fa;margin:0;color:#1e293b}header{background:#17466f;color:#fff;padding:18px 3%}main{max-width:1500px;margin:18px auto;padding:0 14px}.nav{display:flex;gap:7px;flex-wrap:wrap;margin-bottom:14px}.nav a,.btn{background:white;border:1px solid #ccd7e3;border-radius:7px;padding:9px 12px;color:#17466f;text-decoration:none;display:inline-block}button{cursor:pointer}.primary{background:#17466f;color:white}.panel,.card{background:white;border:1px solid #e0e7ef;border-radius:9px;padding:14px;margin:12px 0;overflow:auto}.cards{display:grid;grid-template-columns:repeat(4,1fr);gap:10px}.card b{font-size:25px;display:block;margin-top:8px}table{border-collapse:collapse;width:100%;min-width:720px}td,th{padding:9px;border-bottom:1px solid #e5eaf0;text-align:left}th{background:#f7f9fc}input,select,textarea{padding:8px;border:1px solid #cbd5e1;border-radius:6px;margin:4px}textarea{min-width:300px;min-height:70px}.muted{color:#64748b;font-size:12px}@media(max-width:760px){.cards{grid-template-columns:repeat(2,1fr)}} </style><header><h2>QUẢN LÝ VẬN HÀNH TRẠM BIẾN ÁP</h2>ĐIỆN LỰC PHƯỚC MỸ TRUNG · V3 CLOUD</header><main>{% if user %}<nav class="nav"><a href="/">Tổng quan</a><a href="/daily">Tổng hợp ngày</a><a href="/monthly">Thống kê tháng</a><a href="/tasks">Theo dõi xử lý</a><a href="/imports">Nhập MDAS</a><a href="/capacity">Công suất MBA</a>{% if user.role=='admin' %}<a href="/users">Tài khoản</a><a href="/settings">Cấu hình</a><a href="/backup">Sao lưu dữ liệu</a>{% endif %}<a href="/logout">Đăng xuất ({{user.username}})</a></nav>{% endif %}{% for m in get_flashed_messages() %}<p>{{m}}</p>{% endfor %}{{body|safe}}</main></html>'''
def page(body):return render_template_string(BASE,body=body,user=current_user())
@app.route('/login',methods=['GET','POST'])
def login():
 if request.method=='POST':
  u=User.query.filter_by(username=request.form['username'],active=True).first()
  if u and check_password_hash(u.password_hash,request.form['password']):session['uid']=u.id;return redirect(request.args.get('next') or '/')
  flash('Sai tài khoản hoặc mật khẩu.')
 return render_template_string('<meta charset="utf-8"><h2>Đăng nhập Quản lý TBA PMT</h2><form method="post">Tài khoản <input name="username"><br>Mật khẩu <input type="password" name="password"><br><button>Đăng nhập</button></form>{% for m in get_flashed_messages() %}{{m}}{% endfor %}')
@app.route('/logout')
def logout():session.clear();return redirect('/login')
@app.route('/')
@login_required
def home():
 rows=[]
 for code in db.session.query(Reading.code).distinct():
  r=Reading.query.filter_by(code=code[0]).order_by(Reading.ts.desc()).first()
  if r:rows.append(r)
 counts={x:0 for x in ('Quá tải','Điện áp cao','Điện áp thấp','Lệch pha')}
 for r in rows:
  for a in alerts(r):counts[a]+=1
 body='<div class="cards"><div class="card">Điểm đo<b>'+str(len(rows))+'</b></div>'+''.join(f'<div class="card">{k}<b>{v}</b></div>' for k,v in counts.items())+'</div><div class="panel"><h3>Thông số mới nhất</h3><table><tr><th>Mã điểm đo</th><th>Tên trạm</th><th>Thời gian</th><th>U A/B/C</th><th>Tải</th><th>Cảnh báo</th></tr>'
 for r in rows:body+=f'<tr><td>{r.code}</td><td>{r.name}</td><td>{r.ts}</td><td>{r.ua}/{r.ub}/{r.uc}</td><td>{(round(load_pct(r),1) if load_pct(r)!=None else "Chưa có kVA")}</td><td>{", ".join(alerts(r)) or "Bình thường"}</td></tr>'
 return page(body+'</table></div>')
@app.route('/daily')
@login_required
def daily():
 day=request.args.get('day',date.today().isoformat()); start=datetime.fromisoformat(day); end=start+timedelta(days=1); rows=Reading.query.filter(Reading.ts>=start,Reading.ts<end).all(); found={}
 for r in rows:
  for k in alerts(r):found[(r.code,k)]=r
 types=('Quá tải','Điện áp cao','Điện áp thấp','Lệch pha'); body=f'<div class="panel"><h3>Tổng hợp bất thường hằng ngày</h3><form>Ngày <input type="date" name="day" value="{day}"><button class="btn primary">Xem</button></form><div class="cards">'+''.join(f'<div class="card">{k}<b>{sum(1 for x in found if x[1]==k)}</b></div>' for k in types)+'</div><table><tr><th>Mã TBA</th><th>Tên trạm</th><th>Loại</th><th>Thời điểm</th></tr>'
 for (code,k),r in found.items():body+=f'<tr><td>{code}</td><td>{r.name}</td><td>{k}</td><td>{r.ts}</td></tr>'
 return page(body+'</table></div>')
@app.route('/monthly')
@login_required
def monthly():
 key=request.args.get('month',date.today().strftime('%Y-%m'))
 try:start,end,prev=month_bounds(key)
 except:key=date.today().strftime('%Y-%m');start,end,prev=month_bounds(key)
 cur=month_events(key);old=month_events(prev);same=month_events(f'{int(key[:4])-1:04d}-{key[5:]}');types=('Quá tải','Điện áp cao','Điện áp thấp','Lệch pha');cnt=lambda a,k:len({x['code'] for x in a if x['kind']==k}); oldset={(x['code'],x['kind']) for x in old}
 body=f'<div class="panel"><h3>Thống kê bất thường tháng</h3><form>Tháng <input type="month" name="month" value="{key}"><button class="btn primary">Xem</button></form><table><tr><th>Chỉ tiêu</th><th>{prev}</th><th>{key}</th><th>Cùng kỳ năm trước</th></tr>'+''.join(f'<tr><td>{k}</td><td>{cnt(old,k)}</td><td>{cnt(cur,k)}</td><td>{cnt(same,k)}</td></tr>' for k in types)+'</table><h3>Danh sách TBA bất thường</h3><table><tr><th>Mã điểm đo</th><th>Tên TBA</th><th>Loại</th><th>Số ngày</th><th>Phân loại</th><th>Trạng thái</th><th></th></tr>'
 for x in sorted(cur,key=lambda x:(-x['days'],x['name'])):
  kind='Thường xuyên' if x['days']>=5 else ('Tái diễn' if (x['code'],x['kind']) in oldset else 'Mới'); st=Incident.query.filter_by(code=x['code'],kind=x['kind'],month=key).first(); status=st.status if st else 'Chưa xử lý';body+=f'<tr><td>{x["code"]}</td><td>{x["name"]}</td><td>{x["kind"]}</td><td>{x["days"]}</td><td>{kind}</td><td>{status}</td><td><a class="btn" href="/edit?code={x["code"]}&kind={x["kind"]}&month={key}">Cập nhật</a></td></tr>'
 body+='</table><h3>Top trạm quá tải liên tục trong tháng</h3><p class="muted">Điều kiện: tải từ 100%, kéo dài ít nhất 120 phút; khoảng cách mẫu không quá 45 phút.</p><table><tr><th>STT</th><th>Mã điểm đo</th><th>Tên điểm đo</th><th>% tải liên tục cao nhất</th></tr>'
 for i,x in enumerate(continuous_top(key),1):body+=f'<tr><td>{i}</td><td>{x["code"]}</td><td>{x["name"]}</td><td><b>{x["load"]:.1f}%</b></td></tr>'
 return page(body+'</table></div>')
@app.route('/tasks')
@login_required
def tasks():
 key=request.args.get('month',date.today().strftime('%Y-%m'));arr=month_events(key);body=f'<div class="panel"><h3>Sổ theo dõi giao việc xử lý TBA</h3><form>Tháng <input type="month" name="month" value="{key}"><button class="btn">Lọc</button></form><table><tr><th>TBA</th><th>Bất thường</th><th>Người phụ trách</th><th>Trạng thái</th><th></th></tr>'
 for x in arr:
  s=Incident.query.filter_by(code=x['code'],kind=x['kind'],month=key).first();body+=f'<tr><td>{x["code"]} · {x["name"]}</td><td>{x["kind"]}</td><td>{s.owner if s else ""}</td><td>{s.status if s else "Chưa xử lý"}</td><td><a class="btn" href="/edit?code={x["code"]}&kind={x["kind"]}&month={key}">Cập nhật</a></td></tr>'
 return page(body+'</table></div>')
@app.route('/edit',methods=['GET','POST'])
@login_required
def edit():
 code=request.values.get('code','');kind=request.values.get('kind','');month=request.values.get('month',date.today().strftime('%Y-%m'));s=Incident.query.filter_by(code=code,kind=kind,month=month).first()
 if request.method=='POST':
  if not s:s=Incident(code=code,kind=kind,month=month);db.session.add(s)
  s.status=request.form.get('status','Chưa xử lý');s.owner=request.form.get('owner','');s.action=request.form.get('action','');s.result=request.form.get('result','');db.session.commit();flash('Đã lưu cập nhật xử lý.');return redirect('/tasks?month='+month)
 body=f'<div class="panel"><h3>Cập nhật xử lý TBA</h3><form method="post"><input type="hidden" name="code" value="{code}"><input type="hidden" name="kind" value="{kind}"><input type="hidden" name="month" value="{month}">Trạng thái <select name="status">'+''.join(f'<option {"selected" if (s.status if s else "Chưa xử lý")==v else ""}>{v}</option>' for v in ('Chưa xử lý','Đang xử lý','Đã xử lý'))+f'</select><br>Người phụ trách <input name="owner" value="{s.owner if s else ""}"><br>Biện pháp <textarea name="action">{s.action if s else ""}</textarea><br>Kết quả <textarea name="result">{s.result if s else ""}</textarea><br><button class="btn primary">Lưu</button></form></div>'
 return page(body)
@app.route('/imports',methods=['GET','POST'])
@login_required
def imports():
 if request.method=='POST':
  f=request.files.get('file')
  if f:
   raw=f.read();sha=hashlib.sha256(raw).hexdigest()
   if ImportLog.query.filter_by(sha=sha).first():flash('File này đã được nhập trước đó.')
   else:
    try:
     wb=load_workbook(io.BytesIO(raw),read_only=True,data_only=True);ws=wb[wb.sheetnames[0]];added=skipped=0
     for row in ws.iter_rows(min_row=4,values_only=True):
      if len(row)<30:continue
      code=str(row[1] or '').strip();name=str(row[3] or '').strip();tm=dt(row[4])
      if not code or not tm:continue
      vals=[n(row[i]) for i in (8,9,10,11,12,13,24,28)] # U A/B/C, I A/B/C, P tổng, Q tổng
      fp=hashlib.sha256(f'{code}|{tm.isoformat()}'.encode()).hexdigest()
      if Reading.query.filter_by(fingerprint=fp).first():skipped+=1;continue
      db.session.add(Reading(code=code,name=name,ts=tm,ua=vals[0],ub=vals[1],uc=vals[2],ia=vals[3],ib=vals[4],ic=vals[5],pt=vals[6],qt=vals[7],source=f.filename,fingerprint=fp));
      t=Transformer.query.get(code)
      if not t:db.session.add(Transformer(code=code,name=name))
      added+=1
     db.session.add(ImportLog(filename=f.filename,sha=sha,added=added,skipped=skipped));db.session.commit();flash(f'Đã nhập {added} dòng; bỏ qua {skipped} dòng trùng/không hợp lệ.')
    except Exception as e:db.session.rollback();flash('Lỗi nhập file: '+str(e))
  return redirect('/imports')
 logs=ImportLog.query.order_by(ImportLog.id.desc()).limit(30).all();body='<div class="panel"><h3>Nhập dữ liệu MDAS</h3><p>Chọn file Excel .xlsx/.xlsm; dữ liệu được lưu trực tiếp vào cơ sở dữ liệu Cloud.</p><form method="post" enctype="multipart/form-data"><input type="file" name="file" accept=".xlsx,.xlsm" required><button class="btn primary">Nhập MDAS</button></form><table><tr><th>Tên file</th><th>Thời gian</th><th>Dòng thêm</th><th>Bỏ qua</th></tr>'
 for x in logs:body+=f'<tr><td>{x.filename}</td><td>{x.imported_at}</td><td>{x.added}</td><td>{x.skipped}</td></tr>'
 return page(body+'</table></div>')
@app.route('/capacity',methods=['GET','POST'])
@login_required
def capacity():
 if request.method=='POST':
  f=request.files.get('file')
  if f:
   wb=load_workbook(io.BytesIO(f.read()),read_only=True,data_only=True);rows=list(wb.active.iter_rows(values_only=True));wb.close(); cols={}
   for i,row in enumerate(rows[:15]):
    for j,v in enumerate(row):
     s=str(v or '').lower().strip()
     if 'mã điểm đo' in s or 'ma diem do' in s:cols['code']=j
     if 'công suất' in s or 'kva'==s:cols['kva']=j
     if 'tuyến' in s:cols['feeder']=j
    if 'code' in cols and 'kva' in cols:break
   if 'code' not in cols or 'kva' not in cols:flash('Không tìm thấy cột Mã điểm đo và Công suất MBA (kVA).')
   else:
    for row in rows[i+1:]:
     code=str(row[cols['code']] or '').strip();kva=n(row[cols['kva']])
     if not code or not kva or kva<=0:continue
     t=Transformer.query.get(code) or Transformer(code=code);t.rated_kva=kva;t.feeder=str(row[cols['feeder']] or '') if 'feeder' in cols else t.feeder;db.session.add(t)
    db.session.commit();flash('Đã cập nhật danh mục công suất MBA.')
  return redirect('/capacity')
 trs=Transformer.query.order_by(Transformer.code).all();body='<div class="panel"><h3>Danh mục công suất MBA</h3><form method="post" enctype="multipart/form-data"><input type="file" name="file" accept=".xlsx,.xlsm" required><button class="btn primary">Cập nhật Excel</button></form><table><tr><th>Mã điểm đo</th><th>Tên điểm đo</th><th>Công suất kVA</th><th>Tuyến</th></tr>'
 for t in trs:body+=f'<tr><td>{t.code}</td><td>{t.name}</td><td>{t.rated_kva or "Chưa khai báo"}</td><td>{t.feeder}</td></tr>'
 return page(body+'</table></div>')
@app.route('/settings',methods=['GET','POST'])
@admin_required
def settings():
 if request.method=='POST':
  for k in DEFAULTS:
   v=request.form.get(k)
   if v is not None:
    x=Setting.query.get(k) or Setting(key=k);x.value=v;db.session.add(x)
  db.session.commit();flash('Đã lưu cấu hình.');return redirect('/settings')
 body='<div class="panel"><h3>Cấu hình cảnh báo</h3><form method="post">'
 labels={'u_high':'Điện áp cao (V)','u_low':'Điện áp thấp (V)','imbalance':'Lệch pha (%)','overload':'Quá tải (%)','continuous_minutes':'Liên tục (phút)','max_gap_minutes':'Khoảng cách mẫu tối đa (phút)','nominal_voltage':'Điện áp danh định (V)'}
 for k,v in DEFAULTS.items():body+=f'<label>{labels[k]} <input name="{k}" value="{cfg(k)}"></label><br>'
 return page(body+'<button class="btn primary">Lưu cấu hình</button></form></div>')
@app.route('/users',methods=['GET','POST'])
@admin_required
def users():
 if request.method=='POST':
  username=request.form['username'].strip();password=request.form['password'];role=request.form['role']
  if username and password and not User.query.filter_by(username=username).first():db.session.add(User(username=username,password_hash=generate_password_hash(password),role=role));db.session.commit();flash('Đã tạo tài khoản.')
  else:flash('Tên đăng nhập đã tồn tại hoặc thiếu mật khẩu.')
  return redirect('/users')
 body='<div class="panel"><h3>Tạo tài khoản sử dụng</h3><form method="post">Tài khoản <input name="username" required>Mật khẩu <input name="password" type="password" required>Quyền <select name="role"><option value="viewer">Người dùng</option><option value="admin">Quản trị</option></select><button class="btn primary">Tạo</button></form><table><tr><th>Tài khoản</th><th>Quyền</th><th>Trạng thái</th></tr>'
 for u in User.query.all():body+=f'<tr><td>{u.username}</td><td>{u.role}</td><td>{"Hoạt động" if u.active else "Khóa"}</td></tr>'
 return page(body+'</table></div>')
@app.get('/backup')
@admin_required
def backup():
 mem=io.BytesIO()
 with zipfile.ZipFile(mem,'w',compression=zipfile.ZIP_DEFLATED) as z:
  for model in (User,Transformer,Reading,ImportLog,Incident,Setting):
   out=io.StringIO(newline='')
   writer=csv.writer(out)
   cols=[c.name for c in model.__table__.columns]
   writer.writerow(cols)
   pk=list(model.__table__.primary_key.columns)
   query=model.query.order_by(pk[0]) if pk else model.query
   for obj in query.yield_per(1000): writer.writerow([getattr(obj,c) for c in cols])
   z.writestr(model.__tablename__+'.csv',out.getvalue())
 mem.seek(0)
 filename='sao_luu_quan_ly_TBA_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'.zip'
 return send_file(mem,mimetype='application/zip',as_attachment=True,download_name=filename)

@app.get('/health')
def health():
 try:
  db.session.execute(db.text('SELECT 1'))
  return {'status':'ok','database':'connected','service':'pmt-tba-v3-cloud'}
 except Exception:
  db.session.rollback()
  return {'status':'error','database':'unavailable','service':'pmt-tba-v3-cloud'},503

with app.app_context():init_db()
if __name__=='__main__':app.run(host='0.0.0.0',port=int(os.environ.get('PORT',8080)))