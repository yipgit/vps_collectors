"""Database operations and management."""

import os
from datetime import datetime, timedelta
from typing import List, Optional
from sqlalchemy import create_engine, desc
from sqlalchemy.orm import sessionmaker, Session
from contextlib import contextmanager

from .models import Base, BandwidthRecord, BandwidthData


class Database:
    """Database manager for bandwidth records."""
    
    def __init__(self, database_path: str = "data/bandwidth.db"):
        """Initialize database connection.
        
        Args:
            database_path: Path to SQLite database file
        """
        self.database_path = database_path
        
        # Create data directory if it doesn't exist
        db_dir = os.path.dirname(database_path)
        if db_dir and not os.path.exists(db_dir):
            os.makedirs(db_dir, exist_ok=True)
        
        # Create database engine
        self.engine = create_engine(
            f'sqlite:///{database_path}',
            echo=False,
            connect_args={'check_same_thread': False}
        )
        
        # Create session factory
        self.SessionLocal = sessionmaker(
            autocommit=False,
            autoflush=False,
            bind=self.engine
        )
        
        # Create tables
        self.init_db()
    
    def init_db(self) -> None:
        """Initialize database tables."""
        Base.metadata.create_all(bind=self.engine)
    
    @contextmanager
    def get_session(self) -> Session:
        """Get database session context manager.
        
        Yields:
            SQLAlchemy session
        """
        session = self.SessionLocal()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()
    
    def save_bandwidth_data(
        self,
        data: BandwidthData,
        ip_address: Optional[str] = None
    ) -> BandwidthRecord:
        """Save bandwidth data to database.
        
        Args:
            data: BandwidthData instance
            ip_address: Optional resolved IP address
            
        Returns:
            Saved BandwidthRecord
        """
        record = BandwidthRecord.from_bandwidth_data(data, ip_address)
        
        with self.get_session() as session:
            session.add(record)
            session.flush()
            session.refresh(record)
            return record
    
    def get_latest_record(self, hostname: str) -> Optional[BandwidthRecord]:
        """Get the most recent bandwidth record for a hostname.
        
        Args:
            hostname: VPS hostname
            
        Returns:
            Latest BandwidthRecord or None
        """
        with self.get_session() as session:
            record = session.query(BandwidthRecord).filter(
                BandwidthRecord.hostname == hostname
            ).order_by(
                desc(BandwidthRecord.created_at)
            ).first()
            
            if record:
                # Detach from session
                session.expunge(record)
            return record
    
    def get_history(
        self,
        hostname: str,
        days: int = 30,
        limit: Optional[int] = None
    ) -> List[BandwidthRecord]:
        """Get historical bandwidth records for a hostname.
        
        Args:
            hostname: VPS hostname
            days: Number of days to look back
            limit: Optional maximum number of records to return
            
        Returns:
            List of BandwidthRecord instances
        """
        cutoff_date = datetime.utcnow() - timedelta(days=days)
        
        with self.get_session() as session:
            query = session.query(BandwidthRecord).filter(
                BandwidthRecord.hostname == hostname,
                BandwidthRecord.created_at >= cutoff_date
            ).order_by(
                desc(BandwidthRecord.created_at)
            )
            
            if limit:
                query = query.limit(limit)
            
            records = query.all()
            
            # Detach all records from session
            for record in records:
                session.expunge(record)
            
            return records
    
    def get_all_latest_records(self) -> List[BandwidthRecord]:
        """Get the latest bandwidth record for each hostname.
        
        Returns:
            List of latest BandwidthRecord instances for all hostnames
        """
        with self.get_session() as session:
            # Subquery to get max created_at for each hostname
            from sqlalchemy import func
            subquery = session.query(
                BandwidthRecord.hostname,
                func.max(BandwidthRecord.created_at).label('max_created_at')
            ).group_by(BandwidthRecord.hostname).subquery()
            
            # Join to get full records
            records = session.query(BandwidthRecord).join(
                subquery,
                (BandwidthRecord.hostname == subquery.c.hostname) &
                (BandwidthRecord.created_at == subquery.c.max_created_at)
            ).all()
            
            # Detach all records from session
            for record in records:
                session.expunge(record)
            
            return records
    
    def cleanup_old_records(self, days: int = 90) -> int:
        """Delete records older than specified days.
        
        Args:
            days: Keep records newer than this many days
            
        Returns:
            Number of deleted records
        """
        cutoff_date = datetime.utcnow() - timedelta(days=days)
        
        with self.get_session() as session:
            deleted = session.query(BandwidthRecord).filter(
                BandwidthRecord.created_at < cutoff_date
            ).delete()
            
            return deleted


# Global database instance
_db: Optional[Database] = None


def get_database(database_path: Optional[str] = None) -> Database:
    """Get or create global database instance.
    
    Args:
        database_path: Optional path to database file
        
    Returns:
        Database instance
    """
    global _db
    if _db is None:
        if database_path is None:
            from .config import get_config
            database_path = get_config().database_path
        _db = Database(database_path)
    return _db
