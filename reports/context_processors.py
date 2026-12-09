from .services import alerts


def alert_count(request):
    if not request.user.is_authenticated or not request.user.is_approver:
        return {}
    return {"alert_count": alerts(request.user).count()}
