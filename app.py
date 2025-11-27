from flask import Flask, render_template, request, redirect, url_for
from flask_sqlalchemy import SQLAlchemy
from datetime import datetime, date, timedelta

app = Flask(__name__)
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///study.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db = SQLAlchemy(app)

# --- 資料庫模型 ---
class Subject(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    exam_date = db.Column(db.Date, nullable=False)
    total_hours_needed = db.Column(db.Float, nullable=False)
    hours_studied = db.Column(db.Float, default=0.0) # 總累積已讀
    
    # 用來記錄「今天」讀了多少，確保不遞補
    today_progress = db.Column(db.Float, default=0.0) 
    last_action_date = db.Column(db.Date, nullable=True)

class Settings(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    weekday_hours = db.Column(db.Float, default=2.0)
    weekend_hours = db.Column(db.Float, default=4.0)

with app.app_context():
    db.create_all()
    if not Settings.query.first():
        db.session.add(Settings(weekday_hours=2.0, weekend_hours=4.0))
        db.session.commit()

# --- 核心邏輯：嚴格不遞補排程 ---
def simulate_schedule(days_to_show=7):
    subjects = Subject.query.all()
    settings = Settings.query.first()
    today_date = date.today()
    
    # 建立模擬進度：{id: 總累積已讀}
    simulated_progress = {sub.id: sub.hours_studied for sub in subjects}
    
    weekly_plan = []
    
    # 先計算今天總共已經讀了多少 (所有科目加總)
    total_studied_today_real = sum(s.today_progress for s in subjects if s.last_action_date == today_date)

    for i in range(days_to_show):
        current_date = today_date + timedelta(days=i)
        is_today = (current_date == today_date)
        
        # 1. 設定該日總額度
        is_weekend = current_date.weekday() >= 5
        daily_limit_config = settings.weekend_hours if is_weekend else settings.weekday_hours
        
        # 2. 計算該日「剩餘」可排額度
        remaining_capacity = daily_limit_config
        
        if is_today:
            # 重點：如果是今天，必須扣掉已經做完的
            # 如果你設定 2小時，已經讀了 2小時，remaining_capacity = 0
            # 導致下面的迴圈完全不會排進任何工作 -> 成功阻止遞補！
            remaining_capacity -= total_studied_today_real
            if remaining_capacity < 0: 
                remaining_capacity = 0
        
        weekday_map = ['一', '二', '三', '四', '五', '六', '日']
        weekday_name = weekday_map[current_date.weekday()]
        
        day_tasks = []
        day_allocated_sum = 0
        
        # 3. 找出有效科目
        active_subjects = []
        for sub in subjects:
            days_left = (sub.exam_date - current_date).days
            remaining_work = sub.total_hours_needed - simulated_progress[sub.id]
            
            # 考試當天(days_left=0)不讀書，只讀到前一天
            if days_left > 0 and remaining_work > 0:
                active_subjects.append({
                    'sub': sub,
                    'days_left': days_left,
                    'remaining_work': remaining_work
                })
        
        # 4. 排序：緊急優先
        active_subjects.sort(key=lambda x: (x['days_left'], -x['remaining_work']))
        
        # 5. 分配時間
        for item in active_subjects:
            # 如果額度沒了(例如今天做完了)，直接跳出，不排下一個 -> 確保不遞補
            if remaining_capacity <= 0:
                break 
            
            sub = item['sub']
            
            # 平均分配
            daily_needed = item['remaining_work'] / item['days_left']
            allocation = round(daily_needed * 2) / 2
            if allocation < 0.5: allocation = 0.5
            
            # 限制 A: 不超過總剩餘量
            if allocation > item['remaining_work']:
                allocation = item['remaining_work']
            
            # 限制 B: 不超過當日剩餘額度 (嚴格執行)
            if allocation > remaining_capacity:
                allocation = remaining_capacity
            
            if allocation > 0:
                day_tasks.append({
                    'id': sub.id,
                    'name': sub.name,
                    'hours': allocation,
                    'is_exam_today': False
                })
                
                remaining_capacity -= allocation
                day_allocated_sum += allocation
                simulated_progress[sub.id] += allocation
                remaining_capacity = round(remaining_capacity * 10) / 10

        # 計算顯示用的總數
        display_total = day_allocated_sum
        if is_today:
            # 今天的顯示總數 = 剛剛排的(剩下的) + 已經讀完的
            display_total += total_studied_today_real

        weekly_plan.append({
            'date': current_date.strftime('%m/%d'),
            'weekday': weekday_name,
            'tasks': day_tasks, # 這裡只會包含「還沒做」的任務
            'total': display_total,
            'limit': daily_limit_config,
            'is_full': display_total >= daily_limit_config
        })
            
    return weekly_plan, subjects

# --- 路由 ---

@app.route('/')
def index():
    full_plan, all_subjects = simulate_schedule(days_to_show=7)
    today_plan = full_plan[0] if full_plan else None
    
    progress_pct = 0
    if today_plan and today_plan['limit'] > 0:
        progress_pct = min((today_plan['total'] / today_plan['limit']) * 100, 100)

    return render_template('index.html', 
                           plan=full_plan, 
                           today_plan=today_plan,
                           all_subjects=all_subjects,
                           progress_pct=progress_pct,
                           today=date.today())

@app.route('/add', methods=['GET', 'POST'])
def add_subject():
    if request.method == 'POST':
        name = request.form['name']
        exam_date = datetime.strptime(request.form['exam_date'], '%Y-%m-%d').date()
        total_hours = float(request.form['total_hours'])
        new_sub = Subject(name=name, exam_date=exam_date, total_hours_needed=total_hours,
                          today_progress=0.0, last_action_date=date.today())
        db.session.add(new_sub)
        db.session.commit()
        return redirect(url_for('index'))
    return render_template('add.html')

@app.route('/settings', methods=['GET', 'POST'])
def settings():
    settings = Settings.query.first()
    if request.method == 'POST':
        settings.weekday_hours = float(request.form['weekday'])
        settings.weekend_hours = float(request.form['weekend'])
        db.session.commit()
        return redirect(url_for('index'))
    return render_template('settings.html', settings=settings)

@app.route('/complete/<int:id>/<float:hours>')
def complete_task(id, hours):
    sub = Subject.query.get(id)
    if sub:
        today = date.today()
        # 日期變更重置今日進度
        if sub.last_action_date != today:
            sub.today_progress = 0.0
            sub.last_action_date = today
            
        sub.today_progress += hours
        sub.hours_studied += hours
        db.session.commit()
    return redirect(url_for('index'))

@app.route('/delete/<int:id>')
def delete_subject(id):
    sub = Subject.query.get(id)
    if sub:
        db.session.delete(sub)
        db.session.commit()
    return redirect(url_for('index'))

if __name__ == '__main__':
    app.run(debug=True)