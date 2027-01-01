import os

import requests
from kivy.app import App
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner
from kivy.uix.textinput import TextInput

try:
    from config import API_URL as BUILD_API_URL
except ImportError:
    BUILD_API_URL = ''

API_URL = os.getenv('AVTOQUIZ_API_URL') or BUILD_API_URL or 'http://127.0.0.1:8000'


def text(value, **kw):
    """Ekran kengligiga moslashib, qatorlarga bo'linadigan matn."""
    w = Label(text=str(value), halign='center', size_hint_y=None, **kw)
    w.bind(width=lambda o, v: setattr(o, 'text_size', (v, None)),
           texture_size=lambda o, v: setattr(o, 'height', v[1] + dp(12)))
    return w


def button(title, action):
    w = Button(text=title, halign='center', valign='middle', size_hint_y=None, height=dp(64))
    w.bind(size=lambda o, v: setattr(o, 'text_size', (v[0] - dp(12), None)),
           texture_size=lambda o, v: setattr(o, 'height', max(dp(52), v[1] + dp(24))),
           on_release=lambda *_: action())
    return w


def field(hint, lines=1, **kw):
    return TextInput(hint_text=hint, multiline=lines > 1, size_hint_y=None,
                     height=dp(48) if lines == 1 else dp(28) * lines, **kw)


class AvtoQuizApp(App):
    def build(self):
        self.token = ''
        self.root_box = BoxLayout(orientation='vertical', padding=dp(14))
        self.show_login()
        return self.root_box

    def screen(self, title, widgets, back=True):
        self.root_box.clear_widgets()
        col = BoxLayout(orientation='vertical', spacing=dp(10), size_hint_y=None)
        col.bind(minimum_height=col.setter('height'))
        col.add_widget(text(title, font_size='22sp', bold=True))
        for w in widgets:
            col.add_widget(w)
        if back:
            col.add_widget(button('⬅ Bosh menyu', self.show_home))
        scroll = ScrollView()
        scroll.add_widget(col)
        self.root_box.add_widget(scroll)

    def api(self, path, data=None):
        """Server javobini qaytaradi; xato bo'lsa xabar chiqarib None beradi."""
        try:
            r = requests.request('GET' if data is None else 'POST', API_URL + path, json=data,
                                 headers={'Authorization': 'Bearer ' + self.token}, timeout=20)
            if r.status_code >= 400:
                detail = r.json().get('detail', r.status_code)
                self.notice(detail)
                return None
            return r.json()
        except Exception as e:
            self.notice(f'Serverga ulanib bo‘lmadi: {e}')

    def notice(self, msg):
        scroll = ScrollView()
        scroll.add_widget(text(msg))
        Popup(title='AvtoQuiz', content=scroll, size_hint=(.9, .5)).open()

    def show_login(self):
        self.token = ''
        self.uid_input = field('Telegram ID', input_filter='int')
        self.code = field('6 xonali kod', input_filter='int')
        self.screen('AVTO QUIZ', [
            text('Telegram botga /appcode yuboring. Telegram ID va kodni kiriting.'),
            self.uid_input, self.code, button('Kirish', self.login)], back=False)

    def login(self):
        if not self.uid_input.text or len(self.code.text) != 6:
            return self.notice('ID va 6 xonali kodni kiriting.')
        r = self.api('/auth/login', {'telegram_id': int(self.uid_input.text), 'code': self.code.text})
        if r:
            self.token = r['token']
            self.show_home()

    def show_home(self):
        me = self.api('/me')
        if not me:
            return
        w = me.get('wallet', {})
        items = [text(f"{me['user'].get('full_name') or 'Foydalanuvchi'}\nBepul hujjat: {w.get('free_docs', 0)}"
                      f" | Bepul test: {w.get('free_tests', 0)} | Quizlar: {me.get('my_tests', 0)}")]
        for title, action in (
                ('Test va quiz', self.show_tests),
                ('Professional slayd', lambda: self.show_doc('slayd', 'Professional slayd')),
                ('Referat', lambda: self.show_doc('referat', 'Referat')),
                ('Mustaqil ish', lambda: self.show_doc('mustaqil', 'Mustaqil ish')),
                ('Natijalar', self.show_results), ('Hamyon va to‘lov', self.show_wallet),
                ('Muhim sanalar', self.show_dates), ('Chiqish', self.show_login)):
            items.append(button(title, action))
        self.screen('AVTO QUIZ', items, back=False)

    # Testlar
    def show_tests(self):
        tests = self.api('/tests')
        if tests is None:
            return
        items = [button('➕ Yangi quiz tuzish', self.show_new_test)]
        items += [button(f"{t['title']} ({t['n']} savol)", lambda t=t: self.start_test(t['test_id']))
                  for t in tests]
        number = field('Boshqa test raqami (ID)', input_filter='int')
        items += [number, button('ID bo‘yicha ochish',
                                 lambda: number.text and self.start_test(int(number.text)))]
        self.screen('Test va quiz', items)

    def start_test(self, test_id):
        questions = self.api(f'/tests/{test_id}')
        if questions:
            self.ask(test_id, questions, [])

    def ask(self, test_id, questions, answers):
        i = len(answers)
        if i == len(questions):
            r = self.api(f'/tests/{test_id}/submit', {'answers': answers})
            if r:
                self.screen('Natija', [text(f"{r['score']} / {r['total']} to‘g‘ri")])
            return
        q = questions[i]
        self.screen(f'Savol {i + 1}/{len(questions)}', [text(q['question'])] + [
            button(o, lambda n=n: self.ask(test_id, questions, answers + [n]))
            for n, o in enumerate(q['options'])])

    def show_new_test(self):
        title = field('Quiz nomi')
        body = field('Savol\n#To‘g‘ri javob\nBoshqa javob\n\nKeyingi savol...', lines=10)

        def save():
            if self.api('/tests', {'title': title.text, 'text': body.text}):
                self.show_tests()

        self.screen('Yangi quiz', [
            text('Har savol: 1-qatorda savol, keyin variantlar. To‘g‘ri javob oldiga # qo‘ying. '
                 'Savollar orasida bo‘sh qator qoldiring.'), title, body, button('Saqlash', save)])

    # Slayd, referat, mustaqil ish
    def show_doc(self, kind, title):
        topic = field('Mavzu', lines=3)
        units = Spinner(text='8', values=('5', '8', '10', '12', '15', '20'), size_hint_y=None, height=dp(48))
        lang = Spinner(text='uz', values=('uz', 'ru', 'en'), size_hint_y=None, height=dp(48))

        def start():
            r = self.api('/docs-job', {'kind': kind, 'topic': topic.text.strip(),
                                       'units': int(units.text), 'lang': lang.text})
            if r:
                self.notice(r['status'] + '\nTayyor fayl Telegram botga keladi.')

        def check():
            r = self.api('/docs-job')
            if r:
                self.notice(r['status'])

        self.screen(title, [topic, text('Hajmi (bet yoki slayd)'), units, text('Til'), lang,
                            button('Tayyorlash', start), button('Holatni tekshirish', check)])

    # Natijalar, hamyon, sanalar
    def show_results(self):
        data = self.api('/results')
        if data is None:
            return
        self.screen('Natijalar', [text(f"{r['title']}\n{r['score']}/{r['total']} ({r['percent']}%)")
                                  for r in data] or [text('Hali natija yo‘q.')])

    def show_wallet(self):
        d = self.api('/wallet')
        if not d:
            return
        w = d['wallet']
        items = [text(f"Bepul hujjat: {w['free_docs']} ({d['free_max']} betgacha)\n"
                      f"Bepul test: {w['free_tests']}\n1 bet/slayd: {d['price']} so‘m\n"
                      f"To‘lov Telegram bot orqali. Yordam: {d['admin']}")]
        items += [text(f"{o['kind']}: {o['topic']}\n{o['amount']} so‘m — {o['status']}") for o in d['orders']]
        self.screen('Hamyon va to‘lov', items)

    def show_dates(self):
        data = self.api('/dates')
        if data is None:
            return
        day = field('Sana: 25.03.2027')
        title = field('Nima kuni')

        def save():
            if self.api('/dates', {'day': day.text, 'title': title.text}):
                self.show_dates()

        items = [day, title, button('Qo‘shish', save)]
        items += [text(f"{d['event_date'][3:]}.{d['event_date'][:2]} — {d['title']}") for d in data]
        self.screen('Muhim sanalar', items)
