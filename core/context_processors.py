"""Custom context processors for Django templates."""


def custom_context(request):
    """
    Example custom context processor.
    Returns a dictionary to be added to the template context.
    """
    return {}


def another_context(request):
    """
    Another example context processor.
    """
    return {}


def employee_name(request):
    """
    Adds the employee name from the session to the template context.
    """
    return {"employee_name": request.session.get("employee_name", "")}


def user_role(request):
    """
    Adds the user's role_id from the session to the template context.
    """
    return {"role_id": request.session.get("role_id")}


def plant_code(request):
    """
    Adds the user's plant code from the session to the template context.
    """
    return {"plant_code": request.session.get("plant_code", "")}
