import os, requests
from kivy.app import App
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.label import Label
from kivy.uix.button import Button
from kivy.uix.textinput import TextInput
from kivy.uix.scrollview import ScrollView
from kivy.uix.popup import Popup

try:
    from config import API_URL as BUILD_API_URL
except ImportError:
    BUILD_API_URL = ''

API_URL = os.getenv('AVTOQUIZ_API_URL') or BUILD_API_URL or 'http://127.0.0.1:8000'

class AvtoQuizApp(App):
    def build(self):
        self.token = ''
        self.root_box = BoxLayout(orientation='vertical', padding=dp(18), spacing=dp(12))
        self.show_login()
        return self.root_box

    def show_login(self):
        self.root_box.clear_widgets()
        self.root_box.add_widget(Label(text='AVTO QUIZ', font_size='28sp', bold=True, size_hint_y=None, height=dp(65)))
        self.root_box.add_widget(Label(text='Telegram botga /appcode yuboring. Telegram ID va 6 xonali kodni kiriting.', size_hint_y=None, height=dp(75)))
        self.uid_input = TextInput(hint_text='Telegram ID', multiline=False, input_filter='int', size_hint_y=None, height=dp(48))
        self.code = TextInput(hint_text='6 xonali kod', multiline=False, input_filter='int', size_hint_y=None, height=dp(48))
        self.root_box.add_widget(self.uid_input); self.root_box.add_widget(self.code)
        b=Button(text='Kirish', size_hint_y=None, height=dp(52)); b.bind(on_release=lambda *_: self.login()); self.root_box.add_widget(b)
        self.root_box.add_widget(Label(text='Avval Telegram botdagi /appcode buyrug‘idan kod oling.', size_hint_y=None, height=dp(50)))

    def login(self):
        try:
            r=requests.post(API_URL+'/auth/login',json={'telegram_id':int(self.uid_input.text),'code':self.code.text},timeout=15)
            r.raise_for_status(); self.token=r.json()['token']; self.show_home()
        except Exception as e: self.notice(f'Kirish amalga oshmadi: {e}')

    def show_home(self):
        self.root_box.clear_widgets()
        head=BoxLayout(size_hint_y=None,height=dp(55)); head.add_widget(Label(text='AVTO QUIZ',font_size='24sp',bold=True)); self.root_box.add_widget(head)
        try:
            h={'Authorization':'Bearer '+self.token}
            me=requests.get(API_URL+'/me',headers=h,timeout=15).json()
            name=me.get('user',{}).get('full_name') or 'Foydalanuvchi'
            w=me.get('wallet',{})
            self.root_box.add_widget(Label(text=f'{name}\nBepul hujjat: {w.get("free_docs",0)} | Bepul test: {w.get("free_tests",0)} | Quizlar: {me.get("my_tests",0)}',size_hint_y=None,height=dp(72)))
            features=requests.get(API_URL+'/features',headers=h,timeout=15).json()['features']
        except Exception as e:
            self.notice(f'Serverga ulanib bo‘lmadi: {e}'); return
        sc=ScrollView(); col=BoxLayout(orientation='vertical',spacing=dp(10),size_hint_y=None); col.bind(minimum_height=col.setter('height'))
        for item in features:
            b=Button(text=item['title']+'\n'+item['description'],size_hint_y=None,height=dp(76))
            b.bind(on_release=lambda _,x=item:self.notice(x['title']+' bo‘limi. Bu bo‘limning to‘liq amallari keyingi integratsiya bosqichida ulanadi.'))
            col.add_widget(b)
        sc.add_widget(col); self.root_box.add_widget(sc)
        out=Button(text='Chiqish',size_hint_y=None,height=dp(45)); out.bind(on_release=lambda *_:self.show_login()); self.root_box.add_widget(out)

    def notice(self,msg):
        Popup(title='AvtoQuiz',content=Label(text=str(msg)),size_hint=(.88,.4)).open()

if __name__=='__main__': AvtoQuizApp().run()
