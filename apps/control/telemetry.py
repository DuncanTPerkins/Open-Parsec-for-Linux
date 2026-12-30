"""Versioned host statistics and local, bounded connection history."""
import json
import math
import time

from control import atomic


def aggregate(state, clients, now=None):
    """Sum throughput and counters. Report slowest frame rate and worst timings."""
    telemetry = state.get('telemetry')
    if not isinstance(telemetry, dict) or telemetry.get('version') != 1:
        return None  # Legacy daemon only.
    stamp = telemetry.get('timestamp_ms')
    if type(stamp) is not int or abs((time.time() if now is None else now) * 1000 - stamp) > 6000:
        return {}
    rows = [row for row in telemetry.get('clients', []) if isinstance(row, dict) and row.get('id') in clients]
    result = {}
    for key in ('mbps', 'mbps2', 'delivered_mbps', 'audio_mbps', 'audio_drops', 'dropped_frames',
                'frames', 'retransmits', 'packets_sent', 'fps', 'fps2', 'encode_ms', 'capture_ms', 'rtt',
                'capture_to_bitstream_ms', 'decode_ms', 'congestion_events', 'audio_encode_ms'):
        nums = [row[key] for row in rows if type(row.get(key)) in (int, float)
                and 0 <= row[key] <= 2**64 and math.isfinite(row[key])]
        if nums:
            reduce = min if key in ('fps', 'fps2') else max if key.endswith('_ms') or key == 'rtt' else sum
            result[key] = round(reduce(nums), 3 if key == 'audio_mbps' else 2)
    return result


class History:
    """Remember only the daemon's structured events. Never copy log lines or peer data."""
    def __init__(self, path):
        self.path = path
        self.after = 0
        self.items = []
        try:
            data = json.loads(path.read_text())
            if isinstance(data, dict) and type(data.get('after')) is int:
                self.after = data['after']
                self.items = self.clean(data.get('items'))
        except (OSError, ValueError):
            pass

    def clean(self, events):
        rows = []
        for event in events[-64:] if isinstance(events, list) else []:
            if not isinstance(event, dict) or type(event.get('timestamp_ms')) is not int:
                continue
            if event['timestamp_ms'] <= self.after:
                continue
            row = {key: str(event.get(key) or '')[:160] for key in ('stage', 'event', 'message', 'code', 'attempt')}
            row['timestamp_ms'] = event['timestamp_ms']
            rows.append(row)
        return rows

    def add(self, events):
        new = [row for row in self.clean(events) if row not in self.items]
        if not new:
            return False
        self.items = (self.items + new)[-64:]
        self.save()
        return True

    def clear(self):
        self.after = max([int(time.time() * 1000)] + [row['timestamp_ms'] for row in self.items])
        self.items = []
        self.save()

    def save(self):
        atomic(self.path, json.dumps(dict(after=self.after, items=self.items)))


class RecentTimings:
    """Bounded percentiles of observed worker samples, not per-frame traces."""
    def __init__(self):
        from collections import deque
        self.rows = deque(maxlen=60)
        self.stamp = None

    def observe(self, state, metrics):
        stamp = state.get('telemetry', {}).get('timestamp_ms')
        if stamp is None or not metrics:
            self.rows.clear()
            self.stamp = None
            return {}
        if stamp != self.stamp:
            self.stamp = stamp
            self.rows.append({key: metrics[key] for key in ('capture_ms', 'encode_ms', 'capture_to_bitstream_ms', 'rtt')
                              if key in metrics})
        result = {}
        for key in self.rows[-1]:
            values = sorted(row[key] for row in self.rows if key in row)
            n = len(values)
            if n >= 2:
                result[key] = dict(median=round((values[(n-1)//2] + values[n//2])/2, 2),
                                   p95=values[math.ceil(n*.95)-1], count=n)
        return result
