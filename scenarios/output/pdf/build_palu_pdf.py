from pathlib import Path
import re,html
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet,ParagraphStyle
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,Image,Table,TableStyle,PageBreak,KeepTogether
R=Path('D:/Drone_Sim_Sionna/scenarios'); src=R/'output/PALU_SCIENTIFIC_RECAP_20261118.md'; target=R/'output/pdf/Palu_scientific_recap_20261118.pdf'
if target.exists():raise SystemExit('Output exists; not overwritten')
pdfmetrics.registerFont(TTFont('ArialRu','C:/Windows/Fonts/arial.ttf'));pdfmetrics.registerFont(TTFont('ArialRuBold','C:/Windows/Fonts/arialbd.ttf'));pdfmetrics.registerFontFamily('ArialRu',normal='ArialRu',bold='ArialRuBold',italic='ArialRu',boldItalic='ArialRuBold')
styles=getSampleStyleSheet();styles.add(ParagraphStyle(name='BodyRU',fontName='ArialRu',fontSize=9,leading=13,spaceAfter=5,textColor=colors.HexColor('#273448'),splitLongWords=True));styles.add(ParagraphStyle(name='TitleRU',fontName='ArialRuBold',fontSize=20,leading=25,spaceAfter=12,textColor=colors.HexColor('#122f4d')));styles.add(ParagraphStyle(name='H1RU',fontName='ArialRuBold',fontSize=14,leading=18,spaceBefore=14,spaceAfter=8,textColor=colors.HexColor('#174c71'),keepWithNext=True));styles.add(ParagraphStyle(name='H2RU',fontName='ArialRuBold',fontSize=11,leading=15,spaceBefore=9,spaceAfter=5,textColor=colors.HexColor('#174c71'),keepWithNext=True));styles.add(ParagraphStyle(name='SmallRU',parent=styles['BodyRU'],fontSize=7.5,leading=10,spaceAfter=2));styles.add(ParagraphStyle(name='CaptionRU',parent=styles['SmallRU'],textColor=colors.HexColor('#516779'),spaceAfter=12))
def clean(t):
 t=html.escape(t.strip()).replace('—','-').replace('–','-').replace('−','-').replace('\u2011','-')
 t=re.sub(r'\[([^\]]+)\]\((https?://[^)]+)\)',r'<link href="\2" color="#17688e">\1</link>',t)
 t=re.sub(r'\*\*(.*?)\*\*',r'<b>\1</b>',t);t=re.sub(r'`([^`]+)`',r'<font name="ArialRu">\1</font>',t)
 return t
story=[];lines=src.read_text(encoding='utf-8').splitlines();i=0
while i<len(lines):
 line=lines[i].strip();i+=1
 if not line:continue
 if line.startswith('|'):
  rows=[line]
  while i<len(lines) and lines[i].strip().startswith('|'):rows.append(lines[i].strip());i+=1
  rows=[r for r in rows if not re.match(r'^\|[\s:|-]+\|$',r)]
  cells=[[c.strip() for c in r.strip('|').split('|')] for r in rows]
  n=max(map(len,cells)); cells=[x+['']*(n-len(x)) for x in cells]
  widths=([42*mm,36*mm,95*mm] if n==3 else [173*mm/n]*n)
  table=Table([[Paragraph(clean(c),styles['SmallRU']) for c in row] for row in cells],colWidths=widths,repeatRows=1,hAlign='LEFT')
  table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#dfedf4')),('GRID',(0,0),(-1,-1),.35,colors.HexColor('#b7c7d0')),('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),5),('RIGHTPADDING',(0,0),(-1,-1),5),('TOPPADDING',(0,0),(-1,-1),4),('BOTTOMPADDING',(0,0),(-1,-1),4)]));story.append(table);story.append(Spacer(1,6));continue
 if line.startswith('# '):story.append(Paragraph(clean(line[2:]),styles['TitleRU']));continue
 if line.startswith('## '):story.append(Paragraph(clean(line[3:]),styles['H1RU']));continue
 if line.startswith('### '):story.append(Paragraph(clean(line[4:]),styles['H2RU']));continue
 if line.startswith('- '):story.append(Paragraph('• '+clean(line[2:]),styles['BodyRU']));continue
 story.append(Paragraph(clean(line),styles['BodyRU']))
# Figures kept as an appendix, leaving the terminology and narrative intact.
story.append(PageBreak());story.append(Paragraph('Приложение: визуальные материалы',styles['H1RU']))
for path,caption,w,h in [(R/'output/palu_C3_G1_20261117T221704875389Z_90c0d654/buildings_map.png','Рисунок 1. Контуры зданий OSM в C3 и буфере. Красный квадрат - зона анализа; синий - граница сцены. Это срез базы данных, а не готовая 3D-сцена.',165*mm,165*mm),(R/'output/palu_g2_profiles_20261118/profiles.png','Рисунок 2. Диагностические профили GEDTM30 и Copernicus DSM. Серые полосы - пересечения с контурами зданий; шаг исходных растров около 30 м. Грунт ещё не принят.',173*mm,98*mm)]:
 story.append(Image(str(path),width=w,height=h,kind='proportional'));story.append(Paragraph(caption,styles['CaptionRU']))
def footer(canvas,doc):
 canvas.setFont('ArialRu',8);canvas.setFillColor(colors.HexColor('#657688'));canvas.drawString(18*mm,13*mm,'ПАЛУ 2018  |  промежуточный научно-технический обзор');canvas.drawRightString(192*mm,13*mm,str(doc.page))
doc=SimpleDocTemplate(str(target),pagesize=(210*mm,297*mm),leftMargin=18*mm,rightMargin=19*mm,topMargin=18*mm,bottomMargin=20*mm,title='Палу 2018: научно-технический обзор',author='Drone Sim');doc.build(story,onFirstPage=footer,onLaterPages=footer);print(target)
