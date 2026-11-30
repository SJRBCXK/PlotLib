class Notifier:
    def __init__(self):
        self.subscribers = []



    def subscribe(self,callback):
        self.subscribers.append(callback)


    def notify(self,topic):
        for callback in self.subscribers:
            callback(topic)


def main():
    notifier = Notifier()
    notifier.subscribe(lambda topic: print(f"Content Received topic: {topic}"))
    notifier.subscribe(lambda topic: print(f"Groups Received topic: {topic}"))
    notifier.notify("Group 1")
    notifier.notify("Group 2")
if __name__ == "__main__":
    main()