"""Reproduce the reviewed date-cell color mapping; optional pdfplumber dependency.

Does not fetch or change any evidence, dataset, forecast or publication time.
Visual legend review is still required before accepting a different PDF/layout.
"""
import argparse,calendar,io,json,sys,re
from datetime import date
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from mel.core import ROOT
from mel.reviewed_history import read_snapshot


def main():
    import pdfplumber
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-id',choices=[f'calendar{y}' for y in range(2012,2017)],required=True)
    args=parser.parse_args()
    spec=next(s for s in json.loads((ROOT/'config/reviewed-history.json').read_text('utf8'))['sources'] if s['id']==args.source_id)
    layouts={'calendar2015':('4bccb153ac3f72b141e7aca3a8e95fe3f5e72f9d8d6e925097be13a3a7da7e86',124.6,116.8,[20,170,330,490,630]),
             'calendar2016':('0f14b5791cf0d227bc3178b4301a931100d2e26ed51715d6716cd896f40b3f57',107.2,111.75,[20,176,313,450,575])}
    if args.source_id in layouts:
        sha,x0,dx,bands=layouts[args.source_id];xs=[x0+i*dx for i in range(4)];color=(1.,.6,1.)
    else:
        hashes={'calendar2012':'5cdb637f8ee24e10a1fb12f188e49e49f00c720543c3566ce4e261747ed234b5',
            'calendar2013':'510c31e3bbc1050b336fa36923a707daba7813e997cf426cc79502aebef248e6',
            'calendar2014':'011d83cd3b9b100ed6ebb72163c466e89bb25d5512c006c0bbdffd1a968ca792'}
        sha=hashes[args.source_id];layout=spec['pdf_date_layout'];xs=layout['x_bands'];bands=layout['y_bands'];color=tuple(layout['non_trading_fill_rgb'])
    if spec['sha256']!=sha:raise ValueError('new PDF requires renewed visual/layout review')
    with pdfplumber.open(io.BytesIO(read_snapshot(ROOT,spec))) as pdf:
        if len(pdf.pages)!=1:raise ValueError('unexpected reference calendar layout')
        page=pdf.pages[0];pink=[r for r in page.rects if r.get('non_stroking_color')==color]
        cells={}
        for word in page.extract_words(x_tolerance=1,y_tolerance=1):
            number=re.fullmatch(r'(\d{1,2})(?:◥)?',word['text'])
            if not number:continue
            x=(word['x0']+word['x1'])/2;y=(word['top']+word['bottom'])/2
            if not xs[0]<=x<xs[-1] or not bands[0]<=y<bands[-1]:continue
            month=next(i for i in range(4) if bands[i]<=y<bands[i+1])*3+next(i for i in range(3) if xs[i]<=x<xs[i+1])+1
            day=int(number[1]);year=spec['year']
            if not 1<=day<=calendar.monthrange(year,month)[1]:continue
            d=date(year,month,day)
            if d in cells:raise ValueError('duplicate date cell')
            cells[d]=any(r['x0']<=x<=r['x1'] and r['top']<=y<=r['bottom'] for r in pink)
    if len(cells)!=(366 if calendar.isleap(spec['year']) else 365):raise ValueError('incomplete date cells')
    closed=sorted(str(d) for d,pink in cells.items() if pink and d.weekday()<5)
    opened=sorted(str(d) for d,pink in cells.items() if not pink and d.weekday()>=5)
    if closed!=spec['closed_dates'] or opened!=spec['open_dates']:raise ValueError('registered color interpretation differs')
    print(json.dumps({'source_id':args.source_id,'sha256':sha,'date_cells':len(cells),'closed_weekdays':closed,
        'open_weekend_days':opened,'registered_dates_match':True,'reference_calendar_only':True},ensure_ascii=False))


if __name__=='__main__':main()
