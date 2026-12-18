import geopandas as gpd


def ler_aoi(caminho, crs):
    """Área útil (qualquer formato vetorial) como um único polígono no CRS pedido."""
    return gpd.read_file(caminho).to_crs(crs).union_all()
