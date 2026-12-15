unit UserScript;

// Replace TARGET and OUTFILE before running.
const
  TARGET = 'TARGET_PLUGIN.esp';
  OUTFILE = 'C:\Temp\xedit-export.json';

var
  root: TJsonObject;
  arr: TJsonArray;
  cnt: integer;

procedure Scan(e: IInterface; recSig, recEdid: string);
var
  i: integer;
  item: TJsonObject;
  dt: integer;
  val: string;
begin
  dt := DefType(e);
  if (dt = dtLString) or (dt = dtLenString) then begin
    val := GetEditValue(e);
    if val <> '' then begin
      item := arr.AddObject;
      item.S['rec'] := recSig;
      item.S['edid'] := recEdid;
      item.S['field'] := Signature(e);
      item.S['path'] := PathName(e);
      item.S['value'] := val;
      item.I['def'] := dt;
      Inc(cnt);
    end;
  end;
  for i := 0 to Pred(ElementCount(e)) do
    Scan(ElementByIndex(e, i), recSig, recEdid);
end;

function Initialize: integer;
var
  i, k: integer;
  f, e: IInterface;
  recEdid: string;
  edidElem: IInterface;
begin
  root := TJsonObject.Create;
  root.S['plugin'] := TARGET;
  arr := root.A['entries'];
  cnt := 0;
  for i := 0 to Pred(FileCount) do begin
    f := FileByIndex(i);
    if not SameText(GetFileName(f), TARGET) then Continue;
    for k := 0 to Pred(RecordCount(f)) do begin
      e := RecordByIndex(f, k);
      recEdid := '';
      edidElem := ElementBySignature(e, 'EDID');
      if edidElem <> nil then
        recEdid := GetEditValue(edidElem);
      Scan(e, Signature(e), recEdid);
    end;
  end;
  Result := 0;
end;

function Finalize: integer;
begin
  root.I['count'] := cnt;
  root.SaveToFile(OUTFILE, False, TEncoding.UTF8, True);
  root.Free;
  AddMessage('EXPORTED ' + IntToStr(cnt));
  Result := 0;
end;

end.
