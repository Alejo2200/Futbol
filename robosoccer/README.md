# RobotSoccer Autónomo Virtual - VortexFC
## Proyecto Final - IA Autónoma para RoboCup Soccer Simulation

---

## Estructura del proyecto

```
robosoccer/
├── agent.py              ← Agente individual (un proceso por jugador)
├── launch_team.py        ← Lanzador de equipo completo (11 jugadores)
├── report.py             ← Generador de reporte técnico desde logs
├── agent/
│   ├── connection.py     ← Comunicación UDP con rcssserver
│   ├── parser.py         ← Parser de mensajes del servidor → WorldState
│   └── actions.py        ← Comandos al servidor (kick, dash, turn...)
├── strategy/
│   └── strategy.py       ← IA de posesión: árbol de comportamientos
├── utils/
│   └── tracker.py        ← Estadísticas de posesión por partido
└── logs/                 ← JSON y CSV generados automáticamente
```

---

## Requisitos

```bash
pip install --break-system-packages -r requirements.txt
```

Solo usa la librería estándar de Python (≥ 3.8). Sin dependencias externas.

---

## Cómo ejecutar

### 1. Instalar y lanzar el servidor rcssserver
```bash
# Linux (Ubuntu/Debian)
sudo apt-get install rcssserver

# Lanzar servidor
rcssserver &

# Lanzar monitor visual (opcional)
rcssmonitor &
```

### 2. Lanzar el equipo completo (11 jugadores)
```bash
cd robosoccer/
python launch_team.py --team VortexFC --host localhost --match match_001
```

### 3. Lanzar un jugador individual (para pruebas)
```bash
python agent.py --team VortexFC --unum 7 --host localhost
python agent.py --team VortexFC --unum 1 --goalie --host localhost
```

### 4. Generar reporte técnico (Segundo Corte)
```bash
python report.py --logs logs/
```

---

## Estrategia de IA (resumen)

El agente implementa un **árbol de comportamientos por prioridad**:

| Prioridad | Condición              | Acción                            |
|-----------|------------------------|-----------------------------------|
| 1         | Modo set-play          | Moverse a posición de formación   |
| 2         | Es portero             | Defender área y despejar          |
| 3         | Puede patear           | Pasar / disparar / driblar        |
| 4         | Balón visible          | Perseguir e interceptar           |
| 5         | Balón no visible       | Rotar para buscar                 |

### Posesión y pases
- Evalúa todos los compañeros como candidatos de pase
- Puntúa según: **avance hacia la portería**, **espacio libre**, **distancia**
- Descarta compañeros marcados (< 2.5 m de un rival)
- Si hay ángulo de disparo → **tiro directo**
- Si no hay pase ni disparo → **dribla** esquivando el rival más cercano

### Formación (lado izquierdo)
```
 1-GK  |  2-LD  4-CD  3-RD  |  5-LM  7-CM  6-RM  |  8-LAM  9-RAM  |  10-SS  11-ST
```

---

## Logs generados

Cada partido genera dos archivos en `logs/`:
- `matchXXX_stats.json` → resumen del partido (posesión %, robos, pérdidas)
- `matchXXX_cycles.csv` → log por ciclo (cada 10 ciclos)

---

## Parámetros configurables (`strategy/strategy.py` → `StrategyConfig`)

| Parámetro           | Valor por defecto | Descripción                      |
|---------------------|-------------------|----------------------------------|
| DASH_POWER_SPRINT   | 100               | Potencia máxima de carrera       |
| PASS_POWER_SHORT    | 40                | Potencia de pase corto           |
| PASS_POWER_LONG     | 80                | Potencia de pase largo           |
| STAMINA_CRITICAL    | 1500              | Umbral de stamina crítica        |
| KICKABLE_DIST       | 0.70              | Distancia para considerar balón  |
| MIN_PASS_DIST       | 5.0               | Distancia mínima de pase         |
