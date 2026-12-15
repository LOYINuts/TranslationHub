unit UserScript;

// Replace TARGET and TRANSFILE before running.
// TRANSFILE contains {"entries":[{"path":"...","translation":"..."}]}.
const
  TARGET = 'TARGET_PLUGIN.esp';
  TRANSFILE = 'C:\Temp\xedit-translations.json';

var
  map: TJsonObject;
  cnt: integer;

procedure Scan(e: IInterface);
var
  i, dt: integer;
  p: string;
begin
  dt := DefType(e);
  if (dt = dtLString) or (dt = dtLenString) then begin
    p := PathName(e);
    if map.Contains(p) then begin
      SetEditValue(e, map.S[p]);
      Inc(cnt);
    end;
  end;
  for i := 0 to Pred(ElementCount(e)) do
    Scan(ElementByIndex(e, i));
end;

function Initialize: integer;
var
  j: TJsonObject;
  arr: TJsonArray;
  i, k: integer;
  f: IInterface;
begin
  map := TJsonObject.Create;
  j := TJsonObject.Create;
  try
    j.LoadFromFile(TRANSFILE);
    arr := j.A['entries'];
    for i := 0 to Pred(arr.Count) do
      map.S[arr.O[i].S['path']] := arr.O[i].S['translation'];
  finally
    j.Free;
  end;
  cnt := 0;
  for i := 0 to Pred(FileCount) do begin
    f := FileByIndex(i);
    if not SameText(GetFileName(f), TARGET) then Continue;
    for k := 0 to Pred(RecordCount(f)) do
      Scan(RecordByIndex(f, k));
  end;
  Result := 0;
end;

function Finalize: integer;
begin
  map.Free;
  AddMessage('TRANSLATED ' + IntToStr(cnt));
  Result := 0;
end;

end.
