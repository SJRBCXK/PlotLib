"""演示同一个通知如何传给多个回调。"""


class Notifier:
    """按登记顺序将主题传给订阅的回调。"""
    def __init__(self):
        self.subscribers = []



    def subscribe(self,callback):
        self.subscribers.append(callback)


    def notify(self,topic):
        for callback in self.subscribers:
            callback(topic)


def main():
    """登记两个订阅者，依次发送两个主题。"""
    notifier = Notifier()
    notifier.subscribe(lambda topic: print(f"Content Received topic: {topic}"))
    notifier.subscribe(lambda topic: print(f"Groups Received topic: {topic}"))
    notifier.notify("Group 1")
    notifier.notify("Group 2")
if __name__ == "__main__":
    main()
