# VR-robot

Giver Benjamin ekstra VR-tid i Metas Familiecenter, når Kim eller Helene trykker i familieappen (Cockpit → 🔒 Giv Benjamin mere tid).
Kl. 00.05 sætter robotten grænsen tilbage til aftalen.

## Opsætning
1. **Konfiguration:** udfyld `meta_konto_id` (tallet i adressen på Benjamins side i Familiecenter) og `robot_key`
   (familieappen → Cockpit → Mere → 🔑 Vis robottens nøgle). Gem og start/genstart.
2. **Log ind:** åbn *VR-robot* i sidemenuen → **Log ind på Meta** → tryk og skriv i billedet af Metas side med din egen konto, til du ser *Tidsstyring*.
3. Aftalen pr. ugedag (minutter) kan ændres under Konfiguration.

Robotten gemmer kun browserens login (cookies) i tilføjelsens egen mappe – aldrig din adgangskode.
Udløber login'et, står der "Skal logges ind på Meta" i familieappen; så gentag trin 2.
