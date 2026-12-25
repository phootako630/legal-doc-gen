# 起诉登记表上的律师（#413）：账号显示成什么名字、能不能指派、要不要等他确认收到、表格里写的名字是哪个账号。纯查找，不改账号。
#
# 登记按账号保存指派律师，不按姓名：姓名可能重复，也可能改。
from __future__ import annotations

from collections import Counter

from app.services import auth_store
from app.services.auth_store import UserInfo
from app.services.register_match import EntryView, normalize_key


class Lawyers:
    """某一刻的全部账号（含已停用的）。"""

    def __init__(self, users: list[UserInfo]) -> None:
        self._users = {u.username: u for u in users}
        self._same_name = Counter(normalize_key(u.shown_name) for u in users)

    @classmethod
    def load(cls) -> Lawyers:
        return cls(auth_store.list_users())

    def shown(self, username: str) -> str:
        """姓名；查不到的账号用账号名。"""
        user = self._users.get(username)
        return user.shown_name if user else username

    def label(self, username: str) -> str:
        """指派时显示的名字：几个账号（含已停用的）同名的，带上账号名才分得清。"""
        name = self.shown(username)
        return f"{name}（{username}）" if self._same_name[normalize_key(name)] > 1 else name

    def is_active(self, username: str) -> bool:
        user = self._users.get(username)
        return user is not None and user.active

    def awaits_receipt(self, view: EntryView) -> bool:
        """管理员该等指派律师点「已收到」。账号已停用的点不了，要改派，不算（#438）。"""
        assignee = view.entry.assignee
        return view.unconfirmed and assignee is not None and self.is_active(assignee)

    def assignable(self) -> list[tuple[str, str]]:
        """可以指派的（账号, 显示的名字），按名字排。"""
        active = [(u.username, self.label(u.username)) for u in self._users.values() if u.active]
        return sorted(active, key=lambda item: (item[1], item[0]))

    def is_written_as(self, username: str, text: str) -> bool:
        """text 写的是不是这个账号：姓名、带账号名的写法、账号名都算，不计空格、大小写、全角半角。"""
        forms = (self.shown(username), self.label(username), username)
        return normalize_key(text) in {normalize_key(f) for f in forms}

    def find(self, text: str) -> str | None:
        """
        text 写的是哪个账号：只对上一个、且启用着才返回，否则返回 None，不猜。已停用的也算同名：写的可能是
        已停用的那位，不能因此指派给另一位。
        """
        found = [name for name in self._users if self.is_written_as(name, text)]
        return found[0] if len(found) == 1 and self.is_active(found[0]) else None
