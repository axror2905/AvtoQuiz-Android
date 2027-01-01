import traceback

from kivy.app import App
from kivy.uix.textinput import TextInput


class SafeApp(App):
    """Ilovani ishga tushiradi; xato bo'lsa yopilmasdan matnini ko'rsatadi."""

    title = 'AvtoQuiz'

    def build(self):
        try:
            from avtoquiz_app import AvtoQuizApp
            self.inner = AvtoQuizApp()
            return self.inner.build()
        except Exception:
            text = traceback.format_exc()
            print(text)
            return TextInput(text=text, readonly=True)


if __name__ == '__main__':
    SafeApp().run()
