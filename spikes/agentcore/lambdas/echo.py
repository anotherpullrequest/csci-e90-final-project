import json
def handler(event, context):
    cc = getattr(context, "client_context", None)
    custom = getattr(cc, "custom", None) if cc else None
    print(json.dumps({"event": event, "client_context": custom}))
    return {"received": event, "client_context": custom}
