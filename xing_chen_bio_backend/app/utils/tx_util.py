"""事务辅助装饰器。"""

from __future__ import annotations

from functools import wraps
from typing import Any, Callable, TypeVar

from app.extensions import db

F = TypeVar("F", bound=Callable[..., Any])


def transactional(fn: F) -> F:
    """保证服务层多步写方法在任意异常时显式回滚 session。

    Flask 的全局 errorhandler 只在 HTTP 请求内回滚；若被 Celery、CLI 或内部批量流程
    直接调用，异常后 session 会滞留在脏事务中并持锁。该装饰器兜底 rollback 后原样抛出。
    """

    @wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        except Exception:
            db.session.rollback()
            raise

    return wrapper  # type: ignore[return-value]