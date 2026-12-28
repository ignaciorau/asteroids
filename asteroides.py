"""  
python asteroides.py --historico   # primera carga (10 años + 60 días)
python asteroides.py               # actualización diaria
"""
import logging
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone

import requests
from pymongo import MongoClient, UpdateOne
from dotenv import load_dotenv

load_dotenv()

URL = "https://api.nasa.gov/neo/rest/v1/feed"
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def tramos(inicio, fin):
    while inicio <= fin:
        corte = min(inicio + timedelta(days=6), fin)
        yield inicio, corte
        inicio = corte + timedelta(days=1)


def pedir(inicio, fin, api_key, intentos=5):
    for i in range(intentos):
        try:
            r = requests.get(
                URL,
                params={"start_date": inicio.isoformat(), "end_date": fin.isoformat()},
                headers={"X-Api-Key": api_key},
                timeout=30,
            )
            if r.status_code != 429 and r.status_code < 500:
                r.raise_for_status()
                return r.json()
            motivo = f"HTTP {r.status_code}"
        except (requests.ConnectionError, requests.Timeout) as e:
            motivo = type(e).__name__
        logging.warning("%s en %s, intento %d/%d", motivo, inicio, i + 1, intentos)
        time.sleep(2 ** i * 5)
    raise RuntimeError(f"No se pudo traer {inicio} a {fin}")


def transformar(json_nasa, ahora):
    for objetos in json_nasa["near_earth_objects"].values():
        for o in objetos:
            diametro = o["estimated_diameter"]["meters"]
            for a in o["close_approach_data"]:
                if a["orbiting_body"] != "Earth":
                    continue
                yield {
                    "asteroide_id": o["id"],
                    "nombre": o["name"],
                    "fecha": datetime.fromisoformat(a["close_approach_date"]),
                    "distancia_km": float(a["miss_distance"]["kilometers"]),
                    "distancia_lunar": float(a["miss_distance"]["lunar"]),
                    "velocidad_kmh": float(a["relative_velocity"]["kilometers_per_hour"]),
                    "diametro_min_m": diametro["estimated_diameter_min"],
                    "diametro_max_m": diametro["estimated_diameter_max"],
                    "peligroso": o["is_potentially_hazardous_asteroid"],
                    "actualizado": ahora,
                }


def guardar(coleccion, docs, inicio, fin, ahora):
    if not docs:
        return
    coleccion.bulk_write([
        UpdateOne({"asteroide_id": d["asteroide_id"], "fecha": d["fecha"]}, {"$set": d}, upsert=True)
        for d in docs
    ])
    medianoche = datetime.min.time()
    coleccion.delete_many({
        "fecha": {"$gte": datetime.combine(inicio, medianoche), "$lte": datetime.combine(fin, medianoche)},
        "actualizado": {"$lt": ahora},
    })


def main():
    api_key = os.environ["NASA_API_KEY"]
    coleccion = MongoClient(os.environ["MONGO_URI"])["nasa"]["acercamientos"]
    coleccion.create_index([("asteroide_id", 1), ("fecha", 1)], unique=True)

    hoy = date.today()
    atras = timedelta(days=3650 if "--historico" in sys.argv else 7)
    ahora = datetime.now(timezone.utc)

    for inicio, fin in tramos(hoy - atras, hoy + timedelta(days=60)):
        docs = list(transformar(pedir(inicio, fin, api_key), ahora))
        guardar(coleccion, docs, inicio, fin, ahora)
        logging.info("%s a %s: %d acercamientos", inicio, fin, len(docs))


if __name__ == "__main__":
    main()