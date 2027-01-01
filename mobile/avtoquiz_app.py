import json
import os
import re
import zipfile
from xml.etree import ElementTree

from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Color, Ellipse, Rectangle, RoundedRectangle
from kivy.metrics import dp, sp
from kivy.uix.behaviors import ButtonBehavior
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.image import Image
from kivy.uix.widget import Widget
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput
from kivy.utils import get_color_from_hex as rgb, platform

from parsing import build_manual_question, parse_questions

BLUE = '#0288D1'
HELP_URL = 'https://t.me/AXROR_2905'
GREEN, RED, GREY = '#2E7D32', '#C62828', '#9E9E9E'
ASSETS = os.path.join(os.path.dirname(__file__), 'assets')
LIGHT = {'bg': '#FFFFFF', 'text': '#111111', 'card': '#EEF3F8E6'}
DARK = {'bg': '#121212', 'text': '#F2F2F2', 'card': '#222A30'}


def paint(widget, color, radius=0):
    with widget.canvas.before:
        Color(*rgb(color))
        rect = RoundedRectangle(pos=widget.pos, size=widget.size, radius=[radius])
    widget.bind(pos=lambda o, v: setattr(rect, 'pos', v), size=lambda o, v: setattr(rect, 'size', v))


def label(value, color, size=16, halign='center', **kw):
    w = Label(text=str(value), color=rgb(color), font_size=sp(size), halign=halign,
              size_hint_y=None, **kw)
    w.bind(width=lambda o, v: setattr(o, 'text_size', (v, None)),
           texture_size=lambda o, v: setattr(o, 'height', v[1] + dp(16)))
    return w


class Tap(ButtonBehavior, BoxLayout):
    def __init__(self, action, **kw):
        super().__init__(size_hint_y=None, padding=dp(8), spacing=dp(12), **kw)
        self.bind(minimum_height=self.setter('height'), on_release=lambda *_: action())


def stats(test):
    """(ishlangan, to'g'ri, noto'g'ri, jami)"""
    answers = test.get('answers', [])
    right = sum(a == q['correct'] for a, q in zip(answers, test['questions']))
    return len(answers), right, len(answers) - right, len(test['questions'])


class Donut(Widget):
    """Aylana diagramma: to'g'ri, noto'g'ri, qolgan."""

    def __init__(self, parts, hole, center_text, text_color, **kw):
        super().__init__(size_hint_y=None, height=dp(220), **kw)
        self.parts, self.hole = parts, hole
        self.caption = Label(text=center_text, font_size=sp(30), bold=True, color=rgb(text_color))
        self.add_widget(self.caption)
        self.bind(pos=self.draw, size=self.draw)

    def draw(self, *args):
        side = min(self.width, self.height)
        total = sum(n for n, _ in self.parts) or 1
        self.canvas.before.clear()
        with self.canvas.before:
            start = 0
            for n, color in self.parts:
                end = start + 360 * n / total
                if n:
                    Color(*rgb(color))
                    Ellipse(pos=(self.center_x - side / 2, self.center_y - side / 2),
                            size=(side, side), angle_start=start, angle_end=end)
                start = end
            Color(*rgb(self.hole))
            inner = side * .64
            Ellipse(pos=(self.center_x - inner / 2, self.center_y - inner / 2), size=(inner, inner))
        self.caption.center = self.center


def read_file(path):
    ext = path.rsplit('.', 1)[-1].lower()
    if ext == 'docx':
        ns = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
        with zipfile.ZipFile(path) as z:
            root = ElementTree.fromstring(z.read('word/document.xml'))
        return '\n'.join(''.join(t.text or '' for t in p.iter(ns + 't')) for p in root.iter(ns + 'p'))
    if ext == 'pdf':
        from pypdf import PdfReader
        return '\n'.join(page.extract_text() or '' for page in PdfReader(path).pages)
    if ext == 'txt':
        with open(path, 'rb') as f:
            raw = f.read()
        try:
            return raw.decode('utf-8-sig')
        except UnicodeDecodeError:
            return raw.decode('cp1251', errors='replace')
    raise ValueError('Faqat TXT, DOCX yoki PDF fayl tanlang.')


def read_questions(text):
    """Bot formatlari; topilmasa: bo'sh qator bilan ajratilgan savol va variantlar."""
    found = parse_questions(text)
    if not found:
        for block in re.split(r'\n\s*\n', text.replace('\r', '').strip()):
            head, _, options = block.strip().partition('\n')
            q, error = build_manual_question(head, '', options)
            if q:
                found.append(q)
    return found


class AvtoQuizApp(App):
    def build(self):
        self.store = os.path.join(self.user_data_dir, 'data.json')
        self.data = {'name': '', 'dark': False, 'tests': []}
        try:
            with open(self.store, encoding='utf-8') as f:
                self.data.update(json.load(f))
        except FileNotFoundError:
            pass
        self.draft = []
        self.root_box = BoxLayout(orientation='vertical')
        self.root_box.bind(pos=self.draw_background, size=self.draw_background)
        Window.softinput_mode = 'below_target'
        Window.bind(on_keyboard=self.on_back)
        self.show_home() if self.data['name'] else self.show_register()
        return self.root_box

    def draw_background(self, *args):
        box = self.root_box
        box.canvas.before.clear()
        if not self.data['dark']:
            side = box.width * 1.1
            with box.canvas.before:
                Color(1, 1, 1, 1)
                Rectangle(source=os.path.join(ASSETS, 'background.png'), size=(side, side),
                          pos=(box.center_x - side / 2, box.center_y - side / 2))

    def save(self):
        with open(self.store + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(self.data, f, ensure_ascii=False)
        os.replace(self.store + '.tmp', self.store)

    def on_back(self, window, key, *args):
        if key == 27 and not self.at_home:
            self.show_home()
            return True
        return False

    @property
    def c(self):
        return DARK if self.data['dark'] else LIGHT

    def screen(self, title, widgets, home=False, footer=()):
        self.at_home = home or not self.data['name']
        Window.clearcolor = rgb(self.c['bg'])
        self.root_box.clear_widgets()
        self.draw_background()
        bar = BoxLayout(size_hint_y=None, height=dp(60))
        paint(bar, BLUE)
        bar.add_widget(Label(text=title, font_size=sp(22), bold=True))
        col = BoxLayout(orientation='vertical', spacing=dp(8), padding=dp(12), size_hint_y=None)
        col.bind(minimum_height=col.setter('height'))
        for w in widgets:
            col.add_widget(w)
        scroll = ScrollView()
        scroll.add_widget(col)
        self.root_box.add_widget(bar)
        self.root_box.add_widget(scroll)
        for w in footer:
            box = BoxLayout(size_hint_y=None, padding=(dp(12), dp(4)))
            w.bind(height=lambda o, v, b=box: setattr(b, 'height', v + dp(8)))
            box.height = w.height + dp(8)
            box.add_widget(w)
            self.root_box.add_widget(box)
        if not self.at_home and not footer:
            self.root_box.add_widget(self.button('Bosh sahifa', self.show_home))

    def button(self, title, action, color=BLUE):
        w = Tap(action)
        paint(w, color, dp(8))
        w.add_widget(label(title, '#FFFFFF' if color != self.c['card'] else self.c['text']))
        return w

    def row(self, icon, color, title, action):
        w = Tap(action)
        paint(w, self.c['card'], dp(10))
        badge = Label(text=icon, font_size=sp(22), bold=True, size_hint=(None, None),
                      size=(dp(52), dp(52)), pos_hint={'center_y': .5})
        paint(badge, color, dp(12))
        w.add_widget(badge)
        w.add_widget(label(title, self.c['text'], 18, 'left', pos_hint={'center_y': .5}))
        return w

    def field(self, hint, lines=1):
        return TextInput(hint_text=hint, multiline=lines > 1, size_hint_y=None, font_size=sp(16),
                         height=dp(48) if lines == 1 else dp(30) * lines)

    def notice(self, msg):
        scroll = ScrollView()
        scroll.add_widget(label(msg, '#FFFFFF'))
        Popup(title='AvtoQuiz', content=scroll, size_hint=(.9, .45)).open()

    def show_register(self):
        name = self.field('Ismingiz')

        def register():
            if len(name.text.strip()) < 2:
                return self.notice('Ismingizni yozing.')
            self.data['name'] = name.text.strip()[:50]
            self.save()
            self.show_home()

        self.screen('Ro‘yxatdan o‘tish', [
            label('AvtoQuiz’ga xush kelibsiz!', self.c['text'], 20), name,
            self.button('Boshlash', register)])

    def show_home(self):
        self.screen('Asosiy', [
            Image(source=os.path.join(ASSETS, 'robot.png'), size_hint_y=None, height=dp(180)),
            label(f"Salom, {self.data['name']}!", self.c['text'], 20, bold=True),
            self.row('+', '#43A047', 'Qo‘lda test tuzish', self.show_manual),
            self.row('F', '#FB8C00', 'Fayldan test yaratish', self.pick_file),
            self.row('T', BLUE, f"Testlarim ({len(self.data['tests'])})", self.show_tests),
            self.row('S', '#757575', 'Sozlamalar', self.show_prefs)], home=True)

    def show_prefs(self):
        def toggle():
            self.data['dark'] = not self.data['dark']
            self.save()
            self.show_prefs()

        mode = 'Kunduzgi rejimga o‘tish' if self.data['dark'] else 'Tungi rejimga o‘tish'
        self.screen('Sozlamalar', [
            self.row('R', '#5E35B1', mode, toggle),
            self.row('?', '#E53935', 'Yordam: @AXROR_2905', self.open_help)])

    def open_help(self):
        if platform != 'android':
            import webbrowser
            return webbrowser.open(HELP_URL)
        from jnius import autoclass
        Intent = autoclass('android.content.Intent')
        Uri = autoclass('android.net.Uri')
        activity = autoclass('org.kivy.android.PythonActivity').mActivity
        activity.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(HELP_URL)))

    def add_test(self, title, questions):
        self.data['tests'].insert(0, {'title': title[:100] or 'Test', 'questions': questions})
        self.save()
        self.show_tests()
        self.notice(f'Test saqlandi: {len(questions)} ta savol.')

    def show_manual(self, title=''):
        name = self.field('Test nomi')
        name.text = title
        question = self.field('Savol matni', 3)
        options = self.field('Variantlar, har biri yangi qatorda.\nTo‘g‘ri javob oldiga # qo‘ying.', 5)

        def add(finish):
            if question.text.strip() or options.text.strip() or not finish:
                q, error = build_manual_question(question.text.strip(), '', options.text)
                if error:
                    return self.notice(re.sub(r'^\W+', '', error))
                self.draft.append(q)
            if not finish:
                return self.show_manual(name.text)
            if not self.draft:
                return self.notice('Kamida bitta savol qo‘shing.')
            questions, self.draft = self.draft, []
            self.add_test(name.text.strip(), questions)

        self.screen('Qo‘lda test', [
            name, label(f'Qo‘shilgan savollar: {len(self.draft)}', self.c['text']), question, options,
            self.button('Yana savol qo‘shish', lambda: add(False)),
            self.button('Testni saqlash', lambda: add(True))])

    def pick_file(self):
        if platform != 'android':
            return self.notice('Fayl tanlash faqat Android’da ishlaydi.')
        from android import activity
        from jnius import autoclass
        Intent = autoclass('android.content.Intent')
        intent = Intent(Intent.ACTION_GET_CONTENT)
        intent.setType('*/*')
        intent.addCategory(Intent.CATEGORY_OPENABLE)
        activity.unbind(on_activity_result=self.file_chosen)
        activity.bind(on_activity_result=self.file_chosen)
        autoclass('org.kivy.android.PythonActivity').mActivity.startActivityForResult(intent, 71)

    def file_chosen(self, request, result, intent):
        if request == 71 and result == -1 and intent:
            uri = intent.getData()
            Clock.schedule_once(lambda *_: self.load_file(uri))

    def load_file(self, uri):
        from jnius import autoclass
        path = None
        try:
            resolver = autoclass('org.kivy.android.PythonActivity').mActivity.getContentResolver()
            cursor = resolver.query(uri, None, None, None, None)
            cursor.moveToFirst()
            name = cursor.getString(cursor.getColumnIndex('_display_name'))
            cursor.close()
            path = os.path.join(self.user_data_dir, 'upload.' + name.rsplit('.', 1)[-1].lower())
            stream = resolver.openInputStream(uri)
            buf, total = bytearray(65536), 0
            with open(path, 'wb') as f:
                while (n := stream.read(buf)) != -1:
                    total += n
                    if total > 10 * 1024 * 1024:
                        raise ValueError('Fayl 10 MB dan kichik bo‘lsin.')
                    f.write(buf[:n])
            stream.close()
            questions = read_questions(read_file(path))
            if not questions:
                return self.notice('Savol topilmadi. Har savolda kamida 2 variant va # bilan '
                                   'belgilangan bitta to‘g‘ri javob bo‘lsin.')
            self.add_test(name.rsplit('.', 1)[0], questions)
        except Exception as e:
            self.notice(f'Faylni o‘qib bo‘lmadi: {e}')
        finally:
            if path and os.path.exists(path):
                os.remove(path)

    def show_tests(self):
        rows = [self.row(str(len(t['questions'])), BLUE, t['title'], lambda t=t: self.show_test(t))
                for t in self.data['tests']]
        self.screen('Testlarim', rows or [label('Hali test yo‘q.', self.c['text'])])

    def show_test(self, test):
        done, right, wrong, total = stats(test)

        def restart():
            test['answers'] = []
            self.save()
            self.ask(test)

        def delete():
            self.data['tests'].remove(test)
            self.save()
            self.show_tests()

        items = [label(f'{total} ta savoldan {done} tasi ishlangan', self.c['text'], 18)]
        if 0 < done < total:
            items.append(self.button('Davom etish', lambda: self.ask(test), GREEN))
        if done:
            items += [self.button('Boshidan boshlash', restart),
                      self.button('Natijani ko‘rish', lambda: self.show_result(test))]
        else:
            items.append(self.button('Testni boshlash', restart, GREEN))
        items.append(self.button('Testni o‘chirish', delete, RED))
        self.screen(test['title'], items)

    def ask(self, test, shown=None):
        """shown: javob berilgan savol raqami (ranglar bilan); aks holda navbatdagi savol."""
        answers = test.setdefault('answers', [])
        questions = test['questions']
        i = len(answers) if shown is None else shown
        if i >= len(questions):
            return self.show_result(test)
        q = questions[i]
        done, right, wrong, total = stats(test)
        items = [label(f'To‘g‘ri: {right}    Noto‘g‘ri: {wrong}', self.c['text'], 15),
                 label(q['question'], self.c['text'], 19)]

        def choose(n):
            if len(answers) == i:
                answers.append(n)
                self.save()
                self.ask(test, i)

        for n, option in enumerate(q['options']):
            if shown is None:
                items.append(self.button(option, lambda n=n: choose(n), self.c['card']))
            elif n == q['correct']:
                items.append(self.button(f'{option}\n(to‘g‘ri javob)', lambda: None, GREEN))
            elif n == answers[i]:
                items.append(self.button(f'{option}\n(sizning javobingiz)', lambda: None, RED))
            else:
                items.append(self.button(option, lambda: None, self.c['card']))
        if shown is not None:
            items.append(self.button('Keyingi savol' if i + 1 < total else 'Natija',
                                     lambda: self.ask(test)))
        self.screen(f'Savol {i + 1}/{total}', items,
                    footer=[self.button('To‘xtatish', lambda: self.show_result(test), '#EF6C00')])

    def show_result(self, test):
        done, right, wrong, total = stats(test)
        percent = lambda n, base: round(100 * n / base) if base else 0
        items = [
            label(f'{total} ta savoldan {done} tasi ishlandi', self.c['text'], 19, bold=True),
            Donut([(right, GREEN), (wrong, RED), (total - done, GREY)], self.c['bg'],
                  f'{percent(right, done)}%', self.c['text']),
            label('Markazda: ishlangan savollardagi to‘g‘ri javoblar foizi', self.c['text'], 13),
            self.button(f'To‘g‘ri: {right} ta ({percent(right, total)}%)', lambda: None, GREEN),
            self.button(f'Noto‘g‘ri: {wrong} ta ({percent(wrong, total)}%)', lambda: None, RED),
            self.button(f'Qolgan: {total - done} ta ({percent(total - done, total)}%)', lambda: None, '#757575')]
        if done < total:
            items.append(self.button('Davom etish', lambda: self.ask(test)))
        items.append(self.button('Testlarim', self.show_tests))
        self.screen('Natija', items)
