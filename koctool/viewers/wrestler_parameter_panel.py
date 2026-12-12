"""The parameter values and their adjacent offense/defense charts."""
import tkinter as tk
from tkinter import ttk
from koctool.viewers.parameter_chart import ParameterChart
from koctool.model.editor_labels import PARAMETER_HEADINGS
from koctool.viewers.wrestler_row import table_control


def build_parameters(editor, host, fields, values):
    e = editor
    columns = ttk.Frame(host)
    columns.pack(fill='x', padx=6, pady=6)
    columns.columnconfigure((0, 1), weight=1, uniform='parameter')
    e.parameter_charts = []
    for side, heading in enumerate(('OFFENCE', 'DEFENCE')):
        half = ttk.Frame(columns, padding=8)
        half.grid(row=0, column=side, sticky='nsew', padx=5)
        half.columnconfigure(3, weight=1)
        ttk.Label(half, text='INDEX').grid(row=0, column=0, sticky='w', padx=(0, 16), pady=(0, 8))
        ttk.Label(half, text='POINT', anchor='center').grid(row=0, column=1, sticky='ew', pady=(0, 8))
        items = [f for f in fields if f.section == 'PARAMETER' and f.group == heading]
        for n, field in enumerate(items, 1):
            ttk.Label(half, text=field.label).grid(row=n, column=0, sticky='w', padx=(0, 16), pady=6)
            var = tk.StringVar(e.window, str(values[field.key]))
            e.detail_vars[field.key] = var
            box = ttk.Spinbox(half, from_=field.minimum, to=field.maximum,
                              textvariable=var, width=5, justify='center')
            box.grid(row=n, column=1, pady=6)
            e.detail_controls[field.key] = box
            table_control(box,half,n,2)
            var.trace_add('write', lambda *a, k=field.key: e._detail_changed(k))
            e.section_scrolls['PARAMETER'].bind_wheel(box)
        graph = ttk.Frame(half)
        graph.grid(row=1, column=3, rowspan=max(1, len(items)), sticky='nsew', padx=(12, 0))
        ttk.Label(graph, text=PARAMETER_HEADINGS[side], anchor='center').pack(fill='x')
        chart = ParameterChart(graph, [e.detail_vars[f.key] for f in items],
                               [f.label for f in items], defence=bool(side))
        chart.pack(expand=True)
        e.parameter_charts.append(chart)
