from fastapi import APIRouter, Depends, HTTPException, status
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Product
from app.redis_client import get_redis
from app.schemas import ProductCreate, ProductRead, ProductUpdate

router = APIRouter(prefix="/products", tags=["products"])

CACHE_TTL_SECONDS = 60
CACHE_KEY_PREFIX = "product:sku:"


async def _cache_invalidate(redis: Redis, sku: str) -> None:
    await redis.delete(f"{CACHE_KEY_PREFIX}{sku}")


@router.get("", response_model=list[ProductRead])
async def list_products(db: AsyncSession = Depends(get_db)) -> list[Product]:
    result = await db.scalars(select(Product).order_by(Product.id))
    return list(result.all())


@router.get("/by-sku/{sku}", response_model=ProductRead)
async def get_product_by_sku(
    sku: str,
    db: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_redis),
) -> Product:
    cache_key = f"{CACHE_KEY_PREFIX}{sku}"
    cached_id = await redis.get(cache_key)
    if cached_id is not None:
        product = await db.get(Product, int(cached_id))
        if product is not None:
            return product

    result = await db.scalars(select(Product).where(Product.sku == sku))
    product = result.first()
    if product is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")
    await redis.setex(cache_key, CACHE_TTL_SECONDS, str(product.id))
    return product


@router.get("/{product_id}", response_model=ProductRead)
async def get_product(product_id: int, db: AsyncSession = Depends(get_db)) -> Product:
    product = await db.get(Product, product_id)
    if product is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")
    return product


@router.post("", response_model=ProductRead, status_code=status.HTTP_201_CREATED)
async def create_product(
    body: ProductCreate,
    db: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_redis),
) -> Product:
    existing = await db.scalars(select(Product).where(Product.sku == body.sku))
    if existing.first() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Product with this SKU already exists",
        )
    product = Product(
        sku=body.sku,
        name=body.name,
        description=body.description,
        price=body.price,
        stock=body.stock,
    )
    db.add(product)
    await db.commit()
    await db.refresh(product)
    await _cache_invalidate(redis, product.sku)
    return product


@router.patch("/{product_id}", response_model=ProductRead)
async def update_product(
    product_id: int,
    body: ProductUpdate,
    db: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_redis),
) -> Product:
    product = await db.get(Product, product_id)
    if product is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")

    old_sku = product.sku
    data = body.model_dump(exclude_unset=True)
    for key, value in data.items():
        setattr(product, key, value)

    await db.commit()
    await db.refresh(product)
    await _cache_invalidate(redis, old_sku)
    if old_sku != product.sku:
        await _cache_invalidate(redis, product.sku)
    return product


@router.delete("/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_product(
    product_id: int,
    db: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_redis),
) -> None:
    product = await db.get(Product, product_id)
    if product is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found")
    sku = product.sku
    await db.delete(product)
    await db.commit()
    await _cache_invalidate(redis, sku)
