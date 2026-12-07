from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.quotes import QuoteRepository
from app.repositories.transfers import TransferRepository


class SqlAlchemyUnitOfWork:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.quotes = QuoteRepository(session)
        self.transfers = TransferRepository(session)

    async def flush(self) -> None:
        await self.session.flush()

    async def commit(self) -> None:
        await self.session.commit()

    async def rollback(self) -> None:
        await self.session.rollback()
