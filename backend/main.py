from typing import Annotated

from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from db import get_db
from models import FoodItem, FoodSource
from schemas import FoodItemCreate, FoodItemOut

app = FastAPI()

SessionDep = Annotated[Session, Depends(get_db)]


@app.get("/api/hello")
def hello():
    return {"message": "Hello from Health Hub!"}


def get_current_user_id() -> int:
    return 1  # TODO: read the user from the login token

CurrentUserId = Annotated[int, Depends(get_current_user_id)]


@app.post("/api/foods", response_model=FoodItemOut, status_code=201)
def create_food_item(food_item: FoodItemCreate, db: SessionDep, user_id: CurrentUserId):
    db_food_item = FoodItem(**food_item.model_dump(), source=FoodSource.MANUAL, user_id=user_id)
    db.add(db_food_item)
    db.commit()
    db.refresh(db_food_item)
    return db_food_item

@app.get("/api/foods", response_model=list[FoodItemOut])
def list_food_items(db: SessionDep):
    stmt = select(FoodItem).order_by(FoodItem.name.asc())
    result = db.execute(stmt)
    return result.scalars().all()