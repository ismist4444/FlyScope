"""旧版 ArduCopter USB 临时订阅。只在确认 SR0 原速率为零时启用对应流。"""
GROUPS = {'SR0_RAW_SENS': (1, 20), 'SR0_RC_CHAN': (3, 10), 'SR0_EXTRA1': (10, 20)}


class Subscriptions:
    def __init__(self, tx, target):
        self.tx = tx
        self.target = target
        self.active = set()
        self.pending = set(GROUPS)

    def query(self):
        for name in GROUPS:
            self.tx.param_request_read_send(*self.target, name.encode(), -1, force_mavlink1=True)

    def accept(self, msg):
        if (msg.get_srcSystem(), msg.get_srcComponent()) != self.target or msg.get_type() != 'PARAM_VALUE':
            return
        name = msg.param_id
        if name not in self.pending:
            return
        self.pending.remove(name)
        if msg.param_value == 0:
            group, hz = GROUPS[name]
            self.active.add(group)
            self.tx.request_data_stream_send(*self.target, group, hz, 1, force_mavlink1=True)

    def close(self):
        self.pending.clear()
        for group in sorted(self.active):
            self.tx.request_data_stream_send(*self.target, group, 0, 0, force_mavlink1=True)
            self.active.remove(group)
