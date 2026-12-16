# Design decisions

One entry per important decision: context, options, choice and reason.

## Station name in the output

- **Context:** the challenge maps AEMET's `nombre` to the output field `Station`. AEMET sends an
  internal label ("JCI Estacion meteorologica"); the challenge calls the stations "Meteo Station
  Juan Carlos I" and "Meteo Station Gabriel de Castilla".
- **Options:** copy `nombre` as it comes, or fill `Station` with our name for the requested station.
- **Choice:** our name (`Station.display_name`) in every record; `nombre` is not read.
- **Reason:** business users see the same name they selected, and we do not depend on free text
  from an unreliable source (it could come as "NaN", empty or missing, like the measurements).
