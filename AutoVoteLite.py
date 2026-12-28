from AutoVote import App
from modules import state


if __name__ == "__main__":
    app = App(edition=state.EDITION_LITE)
    app.mainloop()
