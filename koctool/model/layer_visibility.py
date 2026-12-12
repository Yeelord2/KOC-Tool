"""Session layer choices shared by previews and full viewers in one application."""
from collections import OrderedDict
from hashlib import sha256


class LayerVisibility:
    def __init__(self):
        self.roles = {}
        self.models = OrderedDict()

    def model_key(self, data):
        key = sha256(data).digest()
        self.models.setdefault(key, {})
        self.models.move_to_end(key)
        while len(self.models) > 128:
            self.models.popitem(last=False)
        return key

    def visible(self, model, index, role):
        return self.roles.get(role, True) and self.models.get(model, {}).get((role, index), True)

    def set_role(self, role, visible):
        self.roles[role] = visible
        # A deliberate whole-layer choice supersedes older individual strips.
        for overrides in self.models.values():
            for key in [k for k in overrides if k[0] == role]:
                del overrides[key]

    def set_blocks(self, model, blocks, visible):
        overrides = self.models.setdefault(model, {})
        overrides.update({(role, index): visible for index, role in blocks})


def session_visibility(widget):
    root = widget._root()
    if not hasattr(root, '_model_layer_visibility'):
        root._model_layer_visibility = LayerVisibility()
    return root._model_layer_visibility
