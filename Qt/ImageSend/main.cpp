#include <QCoreApplication>
#include <QSharedPointer>
#include <QTimer>
#include "main_test.h"

int main(int argc, char *argv[])
{
	QCoreApplication a(argc, argv);
	QSharedPointer<MainTest> task(new MainTest(&a));

	QTimer::singleShot(0, task.data(), SLOT(run()));
	return a.exec();
}
